/* ── Global Command Palette (Ctrl + K / Cmd + K) ──────────────────────────
 * ค้นหาด่วนทั้งระบบ: เมนู/ทางลัด (0ms), เอกสาร, วิกิ, งาน Kanban, ลูกค้า CRM, สมาชิก
 * เคารพสิทธิ์จริงและโมดูลที่เปิดใช้ในองค์กร 100%
 */

(() => {
  let _cmdTimer = null;
  let _cmdItems = [];
  let _cmdIndex = 0;
  let _cmdReqSeq = 0;

  // คำค้นเสริม (aliases) เพื่อให้พิมพ์ภาษาไทยหรืออังกฤษก็เจอทันที
  const VIEW_KEYWORDS = {
    home: 'หน้าหลัก home dashboard แดชบอร์ด',
    chat: 'แชท ai ถาม ai assistant',
    feed: 'ฟีดทีม ประกาศ โพสต์ feed',
    calendar: 'ปฏิทิน นัดหมาย ตารางงาน calendar',
    attendance: 'ลงเวลา เข้างาน ออกงาน gps attendance checkin',
    leave: 'ลางาน ลาป่วย ลากิจ พักร้อน ปฏิทินวันลา leave',
    'salary-cert': 'หนังสือรับรองเงินเดือน เอกสารรับรอง salary cert',
    kb: 'คลังความรู้ เอกสาร ไฟล์ อัปโหลด kb knowledge',
    kanban: 'กระดานงาน งาน โปรเจกต์ kanban task board',
    meetings: 'บันทึกประชุม ถอดเสียง สรุปประชุม meeting',
    whiteboard: 'ไวท์บอร์ด วาดผัง whiteboard',
    viz: 'วิเคราะห์ข้อมูล กราฟ csv chart analytics',
    crm: 'ลูกค้า ดีล การขาย crm customer',
    quotation: 'ใบเสนอราคา quotation quote',
    'reply-assistant': 'ช่วยตอบแชทลูกค้า ร่างคำตอบ reply',
    dashboard: 'การเงินองค์กร รายจ่าย เบิกเงิน ภาษี บัญชี expense finance',
    'receipt-replacement': 'ใบแทนใบเสร็จ receipt',
    org: 'จัดการองค์กร สมาชิก แผนก ผังองค์กร เชิญสมาชิก org admin',
    'line-groups': 'line ไลน์ ประกาศ บอท กลุ่ม',
    'super-admin': 'super admin ผู้ดูแลระบบสูงสุด',
    settings: 'การตั้งค่า โปรไฟล์ รหัสผ่าน 2fa settings',
    plan: 'แพ็กเกจ บิล ราคา plan billing',
    notifications: 'การแจ้งเตือน notifications',
  };

  function _collectVisibleActions() {
    const actions = [];
    const seen = new Set();

    // 1. เมนูทั้งหมดที่มองเห็นจริงใน Sidebar
    document.querySelectorAll('#navSidebar .nav-item[data-view]').forEach(btn => {
      if (btn.classList.contains('hidden')) return;
      const group = btn.closest('details');
      if (group && group.classList.contains('hidden')) return;
      const v = btn.dataset.view;
      if (!v || seen.has(v)) return;
      seen.add(v);
      const label = (btn.querySelector('span')?.textContent || btn.title || v).trim();
      const groupTitle = group?.querySelector('summary span')?.textContent?.trim() || 'เมนูหลัก';
      actions.push({
        type: 'nav',
        group: 'เมนูและหน้าต่างๆ',
        icon: btn.querySelector('i[data-lucide]')?.getAttribute('data-lucide') || 'arrow-right',
        title: label,
        sub: groupTitle,
        keywords: `${label} ${groupTitle} ${VIEW_KEYWORDS[v] || ''}`.toLowerCase(),
        run: () => showView(v),
      });
    });

    // 2. หน้าย่อยใน Hub ที่ถูกรวมเข้าไปแล้ว (แสดงเฉพาะเมื่อมีสิทธิ์และโมดูลเปิด)
    const modOn = m => !(state.disabledModules && state.disabledModules.has(m));
    const full = !!(state.isSuperAdmin || state.isOrgOwner);
    const canFin = (full || !!state.canViewFinancial) && modOn('dashboard');
    const canKb = full || !!state.canViewKB;
    const canOrg = !!(state.isOrgAdmin || state.isAdmin || state.isSuperAdmin);

    if (canKb) {
      actions.push({
        type: 'nav', group: 'ทางลัดหน้าย่อย', icon: 'book-open',
        title: 'วิกิองค์กร', sub: 'คลังความรู้',
        keywords: 'วิกิองค์กร wiki บทความ คู่มือ คลังความรู้',
        run: () => showView('wiki'),
      });
    }
    if (canFin) {
      actions.push(
        {
          type: 'nav', group: 'ทางลัดหน้าย่อย', icon: 'stamp',
          title: 'ออกหนังสือ 50 ทวิ', sub: 'การเงินองค์กร',
          keywords: '50 ทวิ หัก ณ ที่จ่าย ภาษี wht การเงิน',
          run: () => showView('wht'),
        },
        {
          type: 'nav', group: 'ทางลัดหน้าย่อย', icon: 'cloud',
          title: 'Drive เอกสารการเงิน & พื้นที่คงเหลือ', sub: 'การเงินองค์กร',
          keywords: 'google drive ไดรฟ์ พื้นที่ เอกสารการเงิน storage quota',
          run: () => showView('drive'),
        },
        {
          type: 'nav', group: 'ทางลัดหน้าย่อย', icon: 'receipt',
          title: 'คำขอเบิกเงิน', sub: 'การเงินองค์กร',
          keywords: 'คำขอเบิกเงิน อนุมัติเบิกเงิน approvals expense',
          run: () => { showView('dashboard'); if (typeof switchTab === 'function') switchTab('approvals'); },
        }
      );
    }
    if (canOrg) {
      actions.push(
        {
          type: 'nav', group: 'ทางลัดหน้าย่อย', icon: 'layout-grid',
          title: 'โมดูลที่เปิดใช้ในองค์กร', sub: 'จัดการองค์กร',
          keywords: 'โมดูล เปิดปิด เมนู ซ่อนเมนู modules toggle',
          run: () => { showView('org'); if (typeof switchOrgTab === 'function') switchOrgTab('modules'); },
        },
        {
          type: 'nav', group: 'ทางลัดหน้าย่อย', icon: 'calendar-off',
          title: 'อนุมัติการลา', sub: 'จัดการองค์กร',
          keywords: 'อนุมัติลา คำขอลา รออนุมัติ leave approve',
          run: () => { showView('org'); if (typeof switchOrgTab === 'function') switchOrgTab('leave'); },
        },
        {
          type: 'nav', group: 'ทางลัดหน้าย่อย', icon: 'user-plus',
          title: 'เชิญสมาชิกใหม่', sub: 'จัดการองค์กร',
          keywords: 'เชิญสมาชิก ลิงก์ qr invite member',
          run: () => { showView('org'); if (typeof showInviteMemberModal === 'function') showInviteMemberModal(); },
        }
      );
    }
    // ตั้งค่า & การแจ้งเตือน
    actions.push(
      {
        type: 'nav', group: 'ทางลัดหน้าย่อย', icon: 'settings',
        title: 'การตั้งค่าบัญชี', sub: 'บัญชีผู้ใช้',
        keywords: VIEW_KEYWORDS.settings,
        run: () => showView('settings'),
      },
      {
        type: 'nav', group: 'ทางลัดหน้าย่อย', icon: 'bell',
        title: 'การแจ้งเตือน', sub: 'ทั่วไป',
        keywords: VIEW_KEYWORDS.notifications,
        run: () => showView('notifications'),
      }
    );
    return actions;
  }

  function _renderList(items, loading = false) {
    const box = $('cmdPaletteResults');
    if (!box) return;
    _cmdItems = items;
    if (_cmdIndex >= items.length) _cmdIndex = 0;

    if (!items.length) {
      box.innerHTML = loading
        ? '<p class="ui-empty">กำลังค้นหา...</p>'
        : '<p class="ui-empty">ไม่พบรายการที่ตรงกับคำค้น</p>';
      return;
    }

    const groups = [];
    const byGrp = new Map();
    items.forEach((it, idx) => {
      if (!byGrp.has(it.group)) {
        const arr = [];
        byGrp.set(it.group, arr);
        groups.push([it.group, arr]);
      }
      byGrp.get(it.group).push({ ...it, _idx: idx });
    });

    box.innerHTML = groups.map(([grp, list]) => `
      <div class="cmd-grp">${escHtml(grp)}</div>
      ${list.map(it => `
        <button type="button" class="cmd-item${it._idx === _cmdIndex ? ' active' : ''}" data-cmd-idx="${it._idx}">
          <span class="cmd-ic"><i data-lucide="${escHtml(it.icon || 'arrow-right')}"></i></span>
          <span class="cmd-txt"><b>${escHtml(it.title)}</b>${it.sub ? `<small>${escHtml(it.sub)}</small>` : ''}</span>
        </button>
      `).join('')}
    `).join('') + (loading ? '<p class="cmd-loading">กำลังค้นหาข้อมูลในองค์กร...</p>' : '');

    box.querySelectorAll('.cmd-item').forEach(btn => {
      btn.onmouseenter = () => _setActive(Number(btn.dataset.cmdIdx));
      btn.onclick = () => _runItem(Number(btn.dataset.cmdIdx));
    });
    if (typeof initIcons === 'function') initIcons();
  }

  function _setActive(idx) {
    if (!_cmdItems.length) return;
    _cmdIndex = (idx + _cmdItems.length) % _cmdItems.length;
    const box = $('cmdPaletteResults');
    if (!box) return;
    box.querySelectorAll('.cmd-item').forEach(btn => {
      const active = Number(btn.dataset.cmdIdx) === _cmdIndex;
      btn.classList.toggle('active', active);
      if (active) btn.scrollIntoView({ block: 'nearest' });
    });
  }

  function _runItem(idx) {
    const it = _cmdItems[idx];
    if (!it) return;
    closeCommandPalette();
    try { it.run(); } catch (e) { console.error('Command palette run error:', e); }
  }

  function _buildRemoteItems(data) {
    const out = [];
    (data.files || []).forEach(f => {
      out.push({
        group: 'เอกสารในคลังความรู้',
        icon: 'file-text',
        title: f.name,
        sub: f.category || 'คลังความรู้',
        run: () => {
          showView('kb');
          if (typeof switchKBSubTab === 'function') switchKBSubTab('files');
          const inp = $('kbSearchInput');
          if (inp) { inp.value = f.name; inp.dispatchEvent(new Event('input', { bubbles: true })); }
        },
      });
    });
    (data.wiki || []).forEach(w => {
      out.push({
        group: 'วิกิองค์กร',
        icon: 'book-open',
        title: w.title,
        sub: w.author ? `โดย ${w.author}` : 'บทความวิกิ',
        run: () => {
          showView('wiki');
          setTimeout(() => { if (typeof openWikiPage === 'function') openWikiPage(w.id); }, 180);
        },
      });
    });
    (data.kanban || []).forEach(k => {
      out.push({
        group: 'กระดานงาน (Kanban)',
        icon: k.is_done ? 'check-circle-2' : 'square-kanban',
        title: k.title,
        sub: [k.is_done ? 'เสร็จแล้ว' : 'กำลังทำ', k.assignee && `ผู้รับผิดชอบ: ${k.assignee}`].filter(Boolean).join(' · '),
        run: () => showView('kanban'),
      });
    });
    (data.crm || []).forEach(c => {
      out.push({
        group: 'ลูกค้า (CRM)',
        icon: 'contact',
        title: c.name,
        sub: [c.company, c.phone, c.email].filter(Boolean).join(' · '),
        run: () => showView('crm'),
      });
    });
    (data.members || []).forEach(m => {
      out.push({
        group: 'สมาชิกในองค์กร',
        icon: 'user',
        title: m.display_name,
        sub: [m.position, m.department, `@${m.username}`].filter(Boolean).join(' · '),
        run: () => {
          if (typeof openMobileChat === 'function' && typeof startDirectMessage === 'function') {
            startDirectMessage(m.username, m.display_name);
          } else if (state.isOrgAdmin || state.isAdmin) {
            showView('org');
          }
        },
      });
    });
    return out;
  }

  function _onQueryChange() {
    const inp = $('cmdPaletteInput');
    if (!inp) return;
    const raw = inp.value.trim();
    const q = raw.toLowerCase();
    const localAll = _collectVisibleActions();
    const localHits = q
      ? localAll.filter(a => a.keywords.includes(q) || a.title.toLowerCase().includes(q)).slice(0, 8)
      : localAll.slice(0, 10);

    _cmdIndex = 0;
    if (_cmdTimer) clearTimeout(_cmdTimer);

    if (raw.length < 1) {
      _renderList(localHits, false);
      return;
    }

    _renderList(localHits, true);
    const seq = ++_cmdReqSeq;
    _cmdTimer = setTimeout(async () => {
      try {
        const res = await apiFetch(`/api/command-search?q=${encodeURIComponent(raw)}`);
        if (seq !== _cmdReqSeq) return;
        const remoteHits = (res && res.ok) ? _buildRemoteItems(res) : [];
        _renderList([...localHits, ...remoteHits], false);
      } catch {
        if (seq === _cmdReqSeq) _renderList(localHits, false);
      }
    }, 200);
  }

  function openCommandPalette() {
    const modal = $('cmdPaletteModal');
    const inp = $('cmdPaletteInput');
    if (!modal || !inp) return;
    modal.classList.remove('hidden');
    inp.value = '';
    _cmdIndex = 0;
    _onQueryChange();
    requestAnimationFrame(() => inp.focus());
  }

  function closeCommandPalette() {
    const modal = $('cmdPaletteModal');
    if (modal) modal.classList.add('hidden');
    if (_cmdTimer) clearTimeout(_cmdTimer);
  }

  window.openCommandPalette = openCommandPalette;
  window.closeCommandPalette = closeCommandPalette;

  document.addEventListener('DOMContentLoaded', () => {
    const inp = $('cmdPaletteInput');
    if (inp) {
      inp.addEventListener('input', _onQueryChange);
      inp.addEventListener('keydown', e => {
        if (e.key === 'ArrowDown') { e.preventDefault(); _setActive(_cmdIndex + 1); }
        else if (e.key === 'ArrowUp') { e.preventDefault(); _setActive(_cmdIndex - 1); }
        else if (e.key === 'Enter') { e.preventDefault(); _runItem(_cmdIndex); }
        else if (e.key === 'Escape') { e.preventDefault(); closeCommandPalette(); }
      });
    }
  });

  document.addEventListener('keydown', e => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
      // อย่าเปิดถ้ายังอยู่หน้า Login
      if ($('loginOverlay') && !$('loginOverlay').classList.contains('hidden')) return;
      e.preventDefault();
      const modal = $('cmdPaletteModal');
      if (modal && !modal.classList.contains('hidden')) closeCommandPalette();
      else openCommandPalette();
    } else if (e.key === 'Escape') {
      const modal = $('cmdPaletteModal');
      if (modal && !modal.classList.contains('hidden')) closeCommandPalette();
    }
  });
})();
