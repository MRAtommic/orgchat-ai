// กระดานงาน, วิกิ, Google Drive, ช่วยตอบแชทลูกค้า, วิเคราะห์ข้อมูล

/* ── ชิ้นส่วนกลาง ─────────────────────────────────────────── */

async function apiSend(url, method, body) {
  const res = await apiFetch(url, { method, body: body && JSON.stringify(body) });
  if (res.ok === false) throw new Error(res.message || res.error || 'ทำรายการไม่สำเร็จ');
  return res;
}

// หน้าต่างฟอร์ม: save และ remove คืน promise สำเร็จแล้วหน้าต่างปิดเอง คืน false เพื่อเปิดค้างไว้
// options เป็น null ได้ (เช่น id && {...} ตอนสร้างใหม่) จึงไม่แตกค่าใน parameter ตรงๆ
function openFormModal(title, html, save, options) {
  const { ok = 'บันทึก', remove, removeText = 'ลบ', wide } = options || {};
  const modal = document.createElement('div');
  modal.className = `ui ui-modal${wide ? ' wide' : ''}`;
  modal.innerHTML = `
    <form role="dialog" aria-modal="true" aria-label="${escHtml(title)}">
      <header><h2>${escHtml(title)}</h2><button type="button" class="ui-icon" data-close title="ปิด" aria-label="ปิด"><i data-lucide="x"></i></button></header>
      <div class="body ui-form">${html}<p class="ui-form-err hidden" role="alert" style="color:var(--bad,#ef4444);font-size:.875rem;margin:6px 0 0"></p></div>
      <footer>${remove ? `<button type="button" class="ui-btn danger">${removeText}</button>` : ''}<button class="ui-btn main">${ok}</button></footer>
    </form>`;
  const form = modal.firstElementChild;
  const errEl = form.querySelector('.ui-form-err');
  const run = async (btn, fn) => {
    btn.disabled = true;
    if (errEl) { errEl.textContent = ''; errEl.classList.add('hidden'); }
    try {
      if (await fn(form) !== false) modal.remove();
    } catch (e) {
      const msg = (e && e.displayMessage) || (e && e.message) || 'ทำรายการไม่สำเร็จ';
      if (errEl && msg) {
        errEl.textContent = msg;
        errEl.classList.remove('hidden');
        errEl.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
      }
      if (!e || e.message !== '__billing_handled__') toast(msg, 'error');
    }
    btn.disabled = false;
  };
  form.onsubmit = e => { e.preventDefault(); run(form.querySelector('footer .main'), save); };
  form.querySelector('[data-close]').onclick = () => modal.remove();
  if (remove) form.querySelector('footer .danger').onclick = e => run(e.currentTarget, remove);
  document.body.appendChild(modal);
  initIcons();
  form.querySelector('.body :is(input, textarea, select)')?.focus({ preventScroll: true });
  return form;
}

// ถามข้อความช่องเดียว แทน prompt() ของเบราว์เซอร์
function openNameModal(title, label, value, save, options) {
  return openFormModal(title, `<label>${label}<input class="ui-input" name="text" required autocomplete="off" value="${escHtml(value)}"></label>`,
    f => save(f.elements.text.value.trim()), options);
}

// เมนูใต้ปุ่ม: items = [[ไอคอน, ข้อความ, ฟังก์ชัน], ...]
function openMenu(btn, items) {
  let menu = $('ctxMenu');
  if (!menu) {
    menu = Object.assign(document.createElement('div'), { id: 'ctxMenu', className: 'ui ui-menu', popover: 'auto' });
    menu.onclick = () => menu.hidePopover();
    document.body.appendChild(menu);
  }
  menu.replaceChildren(...items.map(([icon, text, run]) => {
    const b = Object.assign(document.createElement('button'), { type: 'button', className: 'ui-row', onclick: run });
    b.innerHTML = `<i data-lucide="${icon}"></i><span class="grow">${text}</span>`;
    return b;
  }));
  initIcons();
  menu.showPopover();
  const r = btn.getBoundingClientRect();
  menu.style.left = `${Math.max(8, Math.min(r.right - menu.offsetWidth, innerWidth - menu.offsetWidth - 8))}px`;
  menu.style.top = `${Math.max(8, Math.min(r.bottom + 4, innerHeight - menu.offsetHeight - 8))}px`;
}

let _teamUsers = [];
let _teamUsersOrgId = null;
async function loadTeamUsers(force = false) {
  const curOrg = (typeof state !== 'undefined' && state.orgId) || null;
  if (force || !_teamUsers.length || _teamUsersOrgId !== curOrg) {
    _teamUsers = (await apiFetch('/api/users/list')).users || [];
    _teamUsersOrgId = curOrg;
  }
  return _teamUsers;
}
const userName = u => _teamUsers.find(x => x.username === u)?.display_name || u || '';
const shortDate = d => new Date(`${d}T00:00`).toLocaleDateString('th-TH', { day: 'numeric', month: 'short', year: '2-digit' });

// ถาม AI แล้วแสดงคำตอบทีละส่วนใน el
async function streamAi(message, el) {
  el.textContent = 'AI กำลังคิด';
  const res = await fetch('/api/chat', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ message, history: [] }) });
  if (!res.ok) throw new Error((await res.json().catch(() => ({}))).error || 'AI ตอบไม่ได้ในตอนนี้ ลองใหม่อีกครั้ง');
  const reader = res.body.getReader(), decoder = new TextDecoder();
  let buffer = '', text = '';
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const lines = buffer.split('\n');
    buffer = lines.pop();
    for (const line of lines) {
      if (!line.startsWith('data: ')) continue;
      let data;
      try { data = JSON.parse(line.slice(6)); } catch { continue; }
      if (data.error) throw new Error(data.error);
      if (data.content) el.innerHTML = markdownToHtml(text += data.content);
    }
  }
  if (!text.trim()) throw new Error('AI ไม่ได้ส่งคำตอบกลับมา ลองใหม่อีกครั้ง');
}

/* ── กระดานงาน ────────────────────────────────────────────── */

let _board = [];
let _kanbanBoards = [];
let _activeKanbanBoard = null;
let _activeKanbanBoardId = null;
let _boardMeta = {
  permissions: { edit_mode: 'all', allowed_users: [], allow_member_create: true, delete_mode: 'admin', delete_allowed_users: [] },
  can_manage_permissions: false,
  can_create_card: true,
  can_manage_columns: true,
};
let _kanbanViewMode = 'board'; // 'board' | 'people'
let _kanbanFilter = 'all'; // 'all' | 'mine' | 'high' | 'overdue'
let _kanbanCardQuery = '';
let _kanbanMobileColId = null; // คอลัมน์ที่กำลังแสดงบนมือถือ (1 คอลัมน์เต็มจอ ไม่ตัดครึ่ง)
let _kanbanSelectedPerson = ''; // '' = ทุกคน, username = เจาะจงรายบุคคล (กระดานส่วนตัวของคนนั้น)
let _kanbanPersonSearch = '';
let _kanbanHideDone = false;
const isDoneColumn = col => /done|เสร็จ|สำเร็จ/i.test(col?.title || '');
const findCard = id => _board.flatMap(c => c.cards || []).find(c => c.id == id);

function _kanbanCardMatchesFilter(card, col) {
  const myLow = String((typeof state !== 'undefined' && (state.user || state.username)) || '').trim().toLowerCase();
  const done = isDoneColumn(col) || !!card.is_done;
  if (_kanbanFilter === 'mine' && !_cardHasAssignee(card, myLow)) return false;
  if (_kanbanFilter === 'high' && (card.priority !== 'high' || done)) return false;
  if (_kanbanFilter === 'overdue' && !(card.due_date && !done && card.due_date < localDateStr())) return false;
  const q = _kanbanCardQuery.trim().toLowerCase();
  if (q) {
    const hay = `${card.title || ''} ${card.description || ''} ${card.labels || ''} ${card.assignee || ''}`.toLowerCase();
    if (!hay.includes(q)) return false;
  }
  return true;
}

function _syncKanbanMobileSearchBtn() {
  const btn = $('kbMobSearchBtn');
  const filtersEl = $('kanbanBoardFilters');
  const hasActive = _kanbanFilter !== 'all' || !!_kanbanCardQuery.trim();
  if (btn) {
    btn.classList.toggle('hidden', _kanbanViewMode !== 'board');
    btn.classList.toggle('has-filter', hasActive);
    btn.classList.toggle('active', !!(filtersEl && filtersEl.classList.contains('mob-open')));
    btn.setAttribute('aria-expanded', filtersEl && filtersEl.classList.contains('mob-open') ? 'true' : 'false');
  }
}

function toggleKanbanMobileSearch() {
  const filtersEl = $('kanbanBoardFilters');
  if (!filtersEl) return;
  const open = !filtersEl.classList.contains('mob-open');
  filtersEl.classList.toggle('mob-open', open);
  _syncKanbanMobileSearchBtn();
  if (open) {
    const inp = $('kanbanCardSearch');
    if (inp) setTimeout(() => inp.focus(), 40);
  }
}
window.toggleKanbanMobileSearch = toggleKanbanMobileSearch;

function openKanbanCardFromHeader() {
  const isMob = window.innerWidth <= 640;
  const defaultCol = (isMob && _kanbanViewMode === 'board' && _kanbanMobileColId)
    ? _kanbanMobileColId
    : _board[0]?.id;
  openKanbanCard(null, defaultCol);
}
window.openKanbanCardFromHeader = openKanbanCardFromHeader;

function openKanbanMobileMenu(btn) {
  const items = [];
  if (_boardMeta.can_create_card) {
    items.push(['folder-plus', 'สร้างโปรเจกต์ใหม่', () => openKanbanBoardModal()]);
  }
  const b = _activeKanbanBoard;
  if (b && b.can_manage && !b.is_default) {
    items.push(['settings-2', 'ตั้งค่าโปรเจกต์นี้', () => openKanbanBoardModal(_activeKanbanBoardId)]);
  }
  if (_kanbanViewMode === 'board' && _board.length) {
    const curCol = _board.find(c => Number(c.id) === Number(_kanbanMobileColId)) || _board[0];
    if (curCol && (curCol.can_manage ?? _boardMeta.can_manage_columns) !== false) {
      items.push(['columns-3', `จัดการคอลัมน์ "${curCol.title}"`, () => setTimeout(() => kanbanColumnMenu(btn, curCol.id), 0)]);
    }
  }
  if (_boardMeta.can_manage_permissions) {
    items.push(['shield', 'ตั้งค่าสิทธิ์กระดานงาน', () => openKanbanPermissionsModal()]);
  }
  if (!items.length) {
    toast('ไม่มีตัวเลือกเพิ่มเติมสำหรับสิทธิ์ของคุณ', 'info');
    return;
  }
  openMenu(btn, items);
}
window.openKanbanMobileMenu = openKanbanMobileMenu;

function setKanbanFilter(f) {
  _kanbanFilter = f || 'all';
  const sel = $('kanbanFilterSelect');
  if (sel) sel.value = _kanbanFilter;
  _syncKanbanMobileSearchBtn();
  renderKanbanBoard();
}
window.setKanbanFilter = setKanbanFilter;

function setKanbanCardSearch(q) {
  _kanbanCardQuery = q || '';
  _syncKanbanMobileSearchBtn();
  renderKanbanBoard();
}
window.setKanbanCardSearch = setKanbanCardSearch;

function selectKanbanMobileCol(colId) {
  _kanbanMobileColId = Number(colId);
  renderKanbanBoard();
}
window.selectKanbanMobileCol = selectKanbanMobileCol;

function selectKanbanBoard(boardId) {
  _activeKanbanBoardId = boardId ? Number(boardId) : null;
  _kanbanMobileColId = null;
  _kanbanSelectedPerson = '';
  loadKanbanBoard();
}
window.selectKanbanBoard = selectKanbanBoard;

function switchKanbanView(mode) {
  _kanbanViewMode = mode === 'people' ? 'people' : 'board';
  document.querySelectorAll('#kanbanViewTabs button[data-kview]').forEach(btn => {
    const active = btn.dataset.kview === _kanbanViewMode;
    btn.classList.toggle('active', active);
    btn.setAttribute('aria-selected', active ? 'true' : 'false');
  });
  const boardEl = $('kanbanBoard');
  const stageTabsEl = $('kanbanMobileStageTabs');
  const peopleEl = $('kanbanPeopleView');
  const filtersEl = $('kanbanBoardFilters');
  if (boardEl) boardEl.classList.toggle('hidden', _kanbanViewMode !== 'board');
  if (stageTabsEl) stageTabsEl.classList.toggle('hidden', _kanbanViewMode !== 'board');
  if (peopleEl) peopleEl.classList.toggle('hidden', _kanbanViewMode !== 'people');
  if (filtersEl) filtersEl.classList.toggle('hidden', _kanbanViewMode !== 'board');
  _syncKanbanMobileSearchBtn();
  if (_kanbanViewMode === 'people') renderKanbanPeopleView();
  else renderKanbanBoard();
}
window.switchKanbanView = switchKanbanView;

function renderKanbanBoardsHeader() {
  const sel = $('kanbanBoardSelect');
  const banner = $('kanbanBoardBanner');
  const addBoardBtn = $('addKanbanBoardBtn');
  const editBoardBtn = $('editKanbanBoardBtn');
  const projIcon = $('kbProjIcon');
  if (addBoardBtn) addBoardBtn.classList.toggle('hidden', !_boardMeta.can_create_card);

  const b = _activeKanbanBoard;
  if (editBoardBtn) editBoardBtn.classList.toggle('hidden', !(b && b.can_manage && !b.is_default));
  if (projIcon) projIcon.setAttribute('data-lucide', b && b.visibility === 'members' ? 'lock' : 'folder-kanban');

  if (sel) {
    sel.innerHTML = (_kanbanBoards || []).map(item => {
      const prefix = item.visibility === 'members' ? '🔒 ' : '';
      const total = Number(item.total_cards || 0);
      const done = Number(item.done_cards || 0);
      const suffix = total ? ` (${done}/${total})` : '';
      const selected = b && Number(item.id) === Number(b.id) ? ' selected' : '';
      return `<option value="${Number(item.id)}"${selected}>${escHtml(`${prefix}${item.title}${suffix}`)}</option>`;
    }).join('');
  }

  if (banner) {
    if (!b) {
      banner.classList.add('hidden');
      return;
    }
    const isPriv = b.visibility === 'members';
    // แสดงแถบโปรเจกต์เฉพาะเมื่อเป็นโปรเจกต์ที่สร้างแยก หรือเป็นโปรเจกต์ลับ (กระดานหลัก "งานทั่วไป" ไม่ต้องมีแถบรก)
    const showBanner = isPriv || !b.is_default || !!b.description;
    banner.classList.toggle('hidden', !showBanner);
    if (!showBanner) return;

    const allCards = _board.flatMap(c => (c.cards || []).map(card => ({ card, done: isDoneColumn(c) || !!card.is_done })));
    const total = allCards.length;
    const doneCnt = allCards.filter(x => x.done).length;
    const pct = total ? Math.round((doneCnt / total) * 100) : 0;
    const memList = (b.members || []).map(u => _teamUsers.find(x => String(x.username || '').toLowerCase() === String(u).toLowerCase()) || { username: u, display_name: u });
    const visHtml = isPriv
      ? `<span class="kb-vis-pill"><i data-lucide="lock"></i>เห็นเฉพาะ ${memList.length} คน</span>
         <span class="kc-faces">${memList.slice(0, 4).map(p => `<span class="ui-avatar" title="${escHtml(p.display_name)}">${faceHtml(p.avatar_url, p.display_name)}</span>`).join('')}${memList.length > 4 ? `<i>+${memList.length - 4}</i>` : ''}</span>`
      : `<span class="kb-vis-pill"><i data-lucide="globe"></i>ทั้งองค์กร</span>`;
    banner.innerHTML = `
      <div class="kb-banner-left">
        ${visHtml}
        ${b.description ? `<span class="kb-banner-desc">${escHtml(b.description)}</span>` : ''}
      </div>
      ${total ? `
        <div class="kb-progress" title="เสร็จแล้ว ${doneCnt} จาก ${total} งาน">
          <span class="kb-progress-track"><span style="width:${pct}%"></span></span>
          <small>${doneCnt}/${total} (${pct}%)</small>
        </div>` : ''}`;
  }
}

async function openKanbanBoardModal(boardId = null) {
  const users = await loadTeamUsers().catch(() => []);
  const existing = boardId ? (_kanbanBoards || []).find(b => Number(b.id) === Number(boardId)) : null;
  const vis = existing?.visibility || 'members';
  const myLow = String((typeof state !== 'undefined' && (state.user || state.username)) || '').trim().toLowerCase();
  const chosenLow = new Set((existing?.members || (myLow ? [myLow] : [])).map(u => String(u).trim().toLowerCase()));

  const form = openFormModal(existing ? 'ตั้งค่าโปรเจกต์ / กระดานงาน' : 'สร้างโปรเจกต์ใหม่', `
    <label>ชื่อโปรเจกต์หรือกลุ่มงานใหญ่<input class="ui-input" name="title" required maxlength="120" value="${escHtml(existing?.title || '')}" placeholder="เช่น เปิดตัวสินค้า Q2, โปรเจกต์ลูกค้า ABC, งานปิดงบเดือนนี้"></label>
    <label>รายละเอียดสั้นๆ (ไม่บังคับ)<textarea class="ui-input" name="description" rows="2" maxlength="400" placeholder="เป้าหมายหรือขอบเขตของโปรเจกต์นี้">${escHtml(existing?.description || '')}</textarea></label>
    <div class="kanban-perm-modes">
      <label class="kanban-perm-label">ใครสามารถเห็นและอัปเดตงานในโปรเจกต์นี้ได้</label>
      <label class="ui-check perm-opt">
        <input type="radio" name="visibility" value="members" ${vis === 'members' ? 'checked' : ''} onchange="this.form.querySelector('#kbBoardMembersWrap').classList.remove('hidden')">
        <span><b>เฉพาะสมาชิกที่เลือก (+ ผู้ดูแลองค์กร)</b><small>เลือกเฉพาะ 2–3 คนที่ทำงานร่วมกัน คนอื่นในองค์กรจะไม่เห็นแท็บนี้</small></span>
      </label>
      <label class="ui-check perm-opt">
        <input type="radio" name="visibility" value="org" ${vis === 'org' ? 'checked' : ''} onchange="this.form.querySelector('#kbBoardMembersWrap').classList.add('hidden')">
        <span><b>ทุกคนในองค์กร</b><small>สมาชิกทุกคนในองค์กรเห็นโปรเจกต์นี้ได้</small></span>
      </label>
    </div>
    <div id="kbBoardMembersWrap" class="${vis === 'members' ? '' : 'hidden'}">
      <label for="kbBoardMemberSearch">เลือกสมาชิกในโปรเจกต์นี้ <small style="color:var(--muted);font-weight:400">(แจ้งเตือนผ่านแอปและ LINE อัตโนมัติ)</small></label>
      <input class="ui-input" id="kbBoardMemberSearch" placeholder="พิมพ์เพื่อค้นหาชื่อ" oninput="filterChecks(this)">
      <div class="ui-checks">${users.map(u => {
        const uname = u.username || '';
        const checked = chosenLow.has(uname.toLowerCase());
        return `<label class="ui-check"><input type="checkbox" name="members" value="${escHtml(uname)}" ${checked ? 'checked' : ''}>${escHtml(u.display_name || uname)}${u.department ? ` <small>(${escHtml(u.department)})</small>` : ''}</label>`;
      }).join('')}</div>
    </div>`,
  async f => {
    const fd = new FormData(f);
    const title = String(fd.get('title') || '').trim();
    const description = String(fd.get('description') || '').trim();
    const visibility = String(fd.get('visibility') || 'org');
    const members = fd.getAll('members');
    if (!title) throw new Error('กรุณาระบุชื่อโปรเจกต์');
    if (visibility === 'members' && !members.length) throw new Error('กรุณาเลือกสมาชิกอย่างน้อย 1 คนสำหรับโปรเจกต์เฉพาะทีม');
    if (existing) {
      await apiSend(`/api/kanban/boards/${existing.id}`, 'PUT', { title, description, visibility, members });
      toast('บันทึกการตั้งค่าโปรเจกต์แล้ว', 'success');
    } else {
      const res = await apiSend('/api/kanban/boards', 'POST', { title, description, visibility, members });
      if (res?.board?.id) _activeKanbanBoardId = Number(res.board.id);
      toast(visibility === 'members' ? 'สร้างโปรเจกต์เฉพาะทีมและแจ้งเตือนสมาชิกแล้ว' : 'สร้างโปรเจกต์ใหม่แล้ว', 'success');
    }
    loadKanbanBoard();
  }, (existing && existing.can_delete) ? {
    ok: 'บันทึก',
    removeText: 'ลบโปรเจกต์',
    remove: async () => {
      if (!await askFirst(`ลบโปรเจกต์ "${existing.title}" และงานทั้งหมดภายในโปรเจกต์นี้?`)) return false;
      await apiSend(`/api/kanban/boards/${existing.id}`, 'DELETE');
      _activeKanbanBoardId = null;
      toast('ลบโปรเจกต์แล้ว', 'success');
      loadKanbanBoard();
    },
  } : { ok: existing ? 'บันทึก' : 'สร้างโปรเจกต์' });
  return form;
}
window.openKanbanBoardModal = openKanbanBoardModal;

async function loadKanbanBoard() {
  try {
    await loadTeamUsers().catch(() => {});
    const q = _activeKanbanBoardId ? `?board_id=${Number(_activeKanbanBoardId)}` : '';
    let data;
    try {
      data = await apiFetch(`/api/kanban/board${q}`);
    } catch (err) {
      if (_activeKanbanBoardId) {
        _activeKanbanBoardId = null;
        data = await apiFetch('/api/kanban/board');
      } else {
        throw err;
      }
    }
    _board = data.columns || [];
    _kanbanBoards = data.boards || [];
    _activeKanbanBoard = data.board || _kanbanBoards[0] || null;
    if (_activeKanbanBoard && _activeKanbanBoard.id) _activeKanbanBoardId = Number(_activeKanbanBoard.id);
    _boardMeta = {
      permissions: data.permissions || { edit_mode: 'all', allowed_users: [], allow_member_create: true, delete_mode: 'admin', delete_allowed_users: [] },
      can_manage_permissions: !!data.can_manage_permissions,
      can_create_card: data.can_create_card !== false,
      can_manage_columns: data.can_manage_columns !== false,
    };
    const permsBtn = $('kanbanPermsBtn');
    if (permsBtn) permsBtn.classList.toggle('hidden', !_boardMeta.can_manage_permissions);
    const addBtn = $('addKanbanCardBtn');
    if (addBtn) {
      addBtn.classList.toggle('hidden', !_boardMeta.can_create_card);
      addBtn.disabled = !_board.length;
    }
    renderKanbanBoardsHeader();
    _syncKanbanMobileSearchBtn();
    const moreBtn = $('kbMobMoreBtn');
    if (moreBtn) {
      const hasMore = !!(_boardMeta.can_create_card || _boardMeta.can_manage_permissions || _boardMeta.can_manage_columns || (_activeKanbanBoard && _activeKanbanBoard.can_manage && !_activeKanbanBoard.is_default));
      moreBtn.classList.toggle('hidden', !hasMore);
    }
    if (_kanbanViewMode === 'people') renderKanbanPeopleView();
    else renderKanbanBoard();
  } catch (e) {
    const target = _kanbanViewMode === 'people' ? $('kanbanPeopleView') : $('kanbanBoard');
    if (target) target.innerHTML = `<p class="ui-empty">เปิดกระดานงานไม่ได้: ${escHtml(e.message)}</p>`;
  }
}

function kanbanCardHtml(c) {
  const locked = c.can_edit === false;
  const late = c.due_date && !c.is_done && c.due_date < localDateStr();
  const people = (c.assignee || '').split(',').map(a => a.trim()).filter(Boolean)
    .map(u => _teamUsers.find(x => String(x.username || '').toLowerCase() === u.toLowerCase()) || { display_name: u });
  const names = people.map(p => p.display_name).join(', ');
  const clTotal = Number(c.checklist_total || (Array.isArray(c.checklist) ? c.checklist.length : 0));
  const clDone = Number(c.checklist_done || (Array.isArray(c.checklist) ? c.checklist.filter(x => x.done).length : 0));
  const cmtCnt = Number(c.comment_count || 0);
  const chips = [
    c.priority === 'high' && !c.is_done && '<span class="kc-chip bad"><i data-lucide="flag"></i>สำคัญมาก</span>',
    c.due_date && `<span class="kc-chip ${late ? 'bad' : ''}"><i data-lucide="calendar"></i>${late ? 'เลยกำหนด ' : ''}${shortDate(c.due_date)}</span>`,
    clTotal > 0 && `<span class="kc-chip${clDone === clTotal ? ' ok' : ''}"><i data-lucide="check-square"></i>${clDone}/${clTotal}</span>`,
    cmtCnt > 0 && `<span class="kc-chip"><i data-lucide="message-square"></i>${cmtCnt}</span>`,
    c.labels && `<span class="kc-chip">${escHtml(c.labels)}</span>`,
  ].filter(Boolean).join('');
  const faces = people.length ? `<span class="kc-faces" title="${escHtml(names)}" aria-label="ผู้รับผิดชอบ ${escHtml(names)}">${people.slice(0, 3).map(p => `<span class="ui-avatar">${faceHtml(p.avatar_url, p.display_name)}</span>`).join('')}${people.length > 3 ? `<i>+${people.length - 3}</i>` : ''}</span>` : '';
  return `
    <div class="kanban-card ${c.is_done ? 'is-done' : ''}${locked ? ' kanban-locked' : ''}" role="button" tabindex="0" data-card-id="${c.id}" onclick="openKanbanCard(${c.id})" onkeydown="if (event.key === 'Enter') openKanbanCard(${c.id})">
      <b class="${c.is_done ? 'done' : ''}">${escHtml(c.title)}</b>
      ${locked ? '<span class="kc-lock" title="ดูอย่างเดียว — ไม่มีสิทธิ์แก้ไขหรือย้ายงานนี้" aria-label="ดูอย่างเดียว"><i data-lucide="lock"></i></span>' : ''}
      ${c.description ? `<small class="two-lines">${escHtml(c.description)}</small>` : ''}
      ${chips || faces ? `<div class="kc-foot">${chips}${faces}</div>` : ''}
    </div>`;
}

// ขั้นของคอลัมน์ ใช้เป็นสีจุดหน้าชื่อ: คอลัมน์แรก = ยังไม่เริ่ม, คอลัมน์เสร็จ = เขียว, ที่เหลือ = กำลังทำ
const kanbanStage = (col, i) => isDoneColumn(col) ? 'st-done' : i === 0 ? 'st-todo' : 'st-doing';

function renderKanbanBoard() {
  const canCreate = _boardMeta.can_create_card;
  const canManageCols = _boardMeta.can_manage_columns;
  const permsBtn = $('kanbanPermsBtn');
  if (permsBtn) permsBtn.classList.toggle('hidden', !_boardMeta.can_manage_permissions);
  const addBtn = $('addKanbanCardBtn');
  if (addBtn) {
    addBtn.classList.toggle('hidden', !canCreate);
    addBtn.disabled = !_board.length;
  }
  const canDragAny = _board.some(c => (c.cards || []).some(card => card.can_edit !== false));
  const hasFilter = _kanbanFilter !== 'all' || !!_kanbanCardQuery.trim();
  const colRows = _board.map((col, i) => ({
    col,
    i,
    stage: kanbanStage(col, i),
    shownCards: (col.cards || []).filter(card => _kanbanCardMatchesFilter(card, col)),
  }));

  // บนมือถือ: เลือกคอลัมน์เริ่มต้นอัตโนมัติ (คอลัมน์แรกที่มีงาน หรือคอลัมน์แรกสุด) เพื่อแสดงทีละคอลัมน์เต็มจอไม่งง
  if (colRows.length && !colRows.some(x => Number(x.col.id) === Number(_kanbanMobileColId))) {
    const firstWithCards = colRows.find(x => x.shownCards.length > 0) || colRows[0];
    _kanbanMobileColId = Number(firstWithCards.col.id);
  }
  const stageTabsEl = $('kanbanMobileStageTabs');
  if (stageTabsEl) {
    stageTabsEl.innerHTML = colRows.map(({ col, stage, shownCards }) => {
      const active = Number(col.id) === Number(_kanbanMobileColId);
      return `
        <button type="button" class="kb-stage-tab ${stage}${active ? ' active' : ''}" role="tab" aria-selected="${active ? 'true' : 'false'}" onclick="selectKanbanMobileCol(${Number(col.id)})">
          <i class="kc-dot" aria-hidden="true"></i>
          <span>${escHtml(col.title)}</span>
          <small>${shownCards.length}</small>
        </button>`;
    }).join('');
  }

  $('kanbanBoard').innerHTML = colRows.map(({ col, i, stage, shownCards }) => {
    const canManageThisCol = col.can_manage ?? canManageCols;
    const isMobActive = Number(col.id) === Number(_kanbanMobileColId);
    return `
    <section class="kanban-col ${stage}${isMobActive ? ' mob-active' : ''}">
      <header>
        <h2><i class="kc-dot" aria-hidden="true"></i>${escHtml(col.title)}<span class="kc-count">${shownCards.length}</span></h2>
        ${canManageThisCol ? `<button type="button" class="ui-icon" onclick="kanbanColumnMenu(this, ${col.id})" title="จัดการคอลัมน์" aria-label="จัดการคอลัมน์ ${escHtml(col.title)}"><i data-lucide="ellipsis"></i></button>` : ''}
      </header>
      <div class="kanban-cards-list" data-col-id="${col.id}" data-empty="${hasFilter ? 'ไม่มีงานที่ตรงกับตัวกรอง' : (i === 0 ? (canCreate ? 'ยังไม่มีงาน กดเพิ่มงานด้านล่าง' : 'ยังไม่มีงาน') : (canDragAny ? 'ลากงานมาวางตรงนี้' : 'ยังไม่มีงาน'))}">${shownCards.map(kanbanCardHtml).join('')}</div>
      ${canCreate ? `<button type="button" class="ui-act" onclick="openKanbanCard(null, ${col.id})"><i data-lucide="plus"></i>เพิ่มงาน</button>` : ''}
    </section>`;
  }).join('') || (canManageCols
    ? '<p class="ui-empty">ยังไม่มีคอลัมน์<button type="button" class="ui-btn" onclick="openKanbanColumn()"><i data-lucide="plus"></i>เพิ่มคอลัมน์</button></p>'
    : '<p class="ui-empty">ยังไม่มีคอลัมน์</p>');
  initIcons();
  if (typeof Sortable === 'undefined') return;
  document.querySelectorAll('#kanbanBoard .kanban-cards-list').forEach(list => new Sortable(list, {
    group: 'kanban',
    animation: 150,
    delay: 200,
    delayOnTouchOnly: true,
    emptyInsertThreshold: 40,
    filter: '.kanban-locked',
    preventOnFilter: false,
    onMove: evt => !evt.dragged?.classList.contains('kanban-locked'),
    onEnd: dropKanbanCard,
  }));
}

function _cardHasAssignee(card, username) {
  const target = String(username || '').trim().toLowerCase();
  if (!target) return false;
  return (card.assignee || '').split(',').some(a => a.trim().toLowerCase() === target);
}

let _kanbanPersonColId = null;

function selectKanbanPersonCol(colId) {
  _kanbanPersonColId = Number(colId);
  renderKanbanPeopleView();
}
window.selectKanbanPersonCol = selectKanbanPersonCol;

function selectKanbanPerson(username) {
  _kanbanSelectedPerson = username || '';
  _kanbanPersonColId = null;
  renderKanbanPeopleView();
}
window.selectKanbanPerson = selectKanbanPerson;

async function quickMoveKanbanCardCol(cardId, colId) {
  try {
    await moveKanbanCard(cardId, colId, 0, true);
    loadKanbanBoard();
  } catch (e) {
    toast(`ย้ายงานไม่สำเร็จ: ${e.message}`, 'error');
    loadKanbanBoard();
  }
}
window.quickMoveKanbanCardCol = quickMoveKanbanCardCol;

function _buildKanbanPeopleData() {
  const myUser = String((typeof state !== 'undefined' && (state.user || state.username)) || '').trim();
  const myLow = myUser.toLowerCase();
  const allEntries = [];
  _board.forEach((col, colIdx) => {
    (col.cards || []).forEach(card => {
      allEntries.push({ card, col, colIdx, done: isDoneColumn(col) || !!card.is_done });
    });
  });
  const isPrivateBoard = _activeKanbanBoard && _activeKanbanBoard.visibility === 'members';
  const allowedMemberSet = isPrivateBoard
    ? new Set((_activeKanbanBoard.members || []).map(u => String(u).trim().toLowerCase()))
    : null;
  const membersMap = new Map();
  (_teamUsers || []).forEach(u => {
    const uname = String(u.username || '').trim();
    if (!uname) return;
    if (allowedMemberSet && !allowedMemberSet.has(uname.toLowerCase())) return;
    membersMap.set(uname.toLowerCase(), {
      username: uname,
      display_name: u.display_name || uname,
      avatar_url: u.avatar_url || '',
      department: u.department || '',
      position: u.position || '',
    });
  });
  allEntries.forEach(({ card }) => {
    (card.assignee || '').split(',').map(a => a.trim()).filter(Boolean).forEach(uname => {
      if (!membersMap.has(uname.toLowerCase())) {
        membersMap.set(uname.toLowerCase(), { username: uname, display_name: uname, avatar_url: '', department: '', position: '' });
      }
    });
  });
  const openCountOf = uname => allEntries.filter(e => _cardHasAssignee(e.card, uname) && !e.done).length;
  const members = [...membersMap.values()].sort((a, b) => {
    const aMe = a.username.toLowerCase() === myLow ? 0 : 1;
    const bMe = b.username.toLowerCase() === myLow ? 0 : 1;
    if (aMe !== bMe) return aMe - bMe;
    const diff = openCountOf(b.username) - openCountOf(a.username);
    if (diff !== 0) return diff;
    return (a.display_name || a.username).localeCompare(b.display_name || b.username, 'th');
  });
  return { myUser, myLow, allEntries, membersMap, members };
}

function _renderKanbanPeopleBody() {
  const bodyEl = $('kpMembersBody');
  if (!bodyEl) return;
  const canCreate = _boardMeta.can_create_card;
  const { myLow, allEntries, members } = _buildKanbanPeopleData();
  const q = _kanbanPersonSearch.trim().toLowerCase();
  const filteredMembers = members.filter(m =>
    !q || `${m.display_name} ${m.username} ${m.department} ${m.position}`.toLowerCase().includes(q)
  );
  const unassigned = allEntries.filter(e => !(e.card.assignee || '').trim() && (!_kanbanHideDone || !e.done));

  const renderTaskRow = ({ card, col, colIdx, done }) => {
    const late = card.due_date && !done && card.due_date < localDateStr();
    const locked = card.can_edit === false;
    const stageCls = kanbanStage(col, colIdx);
    const clTotal = Number(card.checklist_total || (Array.isArray(card.checklist) ? card.checklist.length : 0));
    const clDone = Number(card.checklist_done || (Array.isArray(card.checklist) ? card.checklist.filter(x => x.done).length : 0));
    return `
      <div class="kp-task-row ${done ? 'is-done' : ''}">
        <span class="kc-dot ${stageCls}" aria-hidden="true"></span>
        <button type="button" class="kp-task-main" onclick="openKanbanCard(${card.id})">
          <b class="${done ? 'done' : ''}">${escHtml(card.title)}</b>
          <span class="kp-task-meta">
            ${card.priority === 'high' && !done ? '<span class="kc-chip bad"><i data-lucide="flag"></i>สำคัญมาก</span>' : ''}
            ${card.due_date ? `<span class="kc-chip ${late ? 'bad' : ''}"><i data-lucide="calendar"></i>${late ? 'เลยกำหนด ' : ''}${shortDate(card.due_date)}</span>` : ''}
            ${clTotal > 0 ? `<span class="kc-chip${clDone === clTotal ? ' ok' : ''}"><i data-lucide="check-square"></i>${clDone}/${clTotal}</span>` : ''}
          </span>
        </button>
        ${locked
          ? `<span class="ui-tag">${escHtml(col.title)}</span>`
          : `<span class="ui-tag kp-stage-badge">${escHtml(col.title)}</span>
             <select class="ui-input kp-status-select" aria-label="เปลี่ยนสถานะงาน" onchange="quickMoveKanbanCardCol(${card.id}, Number(this.value))">
              ${_board.map(c => `<option value="${c.id}" ${c.id == col.id ? 'selected' : ''}>${escHtml(c.title)}</option>`).join('')}
            </select>`}
      </div>`;
  };

  bodyEl.innerHTML = `
    <div class="kp-members-grid">
      ${filteredMembers.map(m => {
        const allM = allEntries.filter(e => _cardHasAssignee(e.card, m.username));
        const shown = _kanbanHideDone ? allM.filter(e => !e.done) : allM;
        const openCnt = allM.filter(e => !e.done).length;
        const doneCnt = allM.filter(e => e.done).length;
        const isMe = m.username.toLowerCase() === myLow;
        const subText = allM.length
          ? [m.department, `ค้าง ${openCnt} · เสร็จ ${doneCnt}`].filter(Boolean).join(' · ')
          : [m.department, 'ยังไม่มีงาน'].filter(Boolean).join(' · ');
        return `
          <section class="ui-card kp-member-card${shown.length ? '' : ' is-idle'}">
            <div class="kp-member-head">
              <button type="button" class="kp-member-ident" onclick="selectKanbanPerson('${_jsq(m.username)}')" title="ดูกระดานงานของ ${escHtml(m.display_name)}">
                <span class="ui-avatar">${faceHtml(m.avatar_url, m.display_name)}</span>
                <span class="kp-member-info">
                  <b>${escHtml(m.display_name)}${isMe ? ' <small>(คุณ)</small>' : ''}</b>
                  <small>${escHtml(subText)}</small>
                </span>
                <i data-lucide="chevron-right" class="kp-chev" aria-hidden="true"></i>
              </button>
              ${canCreate && _board.length ? `<button type="button" class="ui-btn kp-assign-btn" onclick="openKanbanCard(null, ${_board[0].id}, '${_jsq(m.username)}')"><i data-lucide="plus"></i>ให้งาน</button>` : ''}
            </div>
            ${shown.length ? `<div class="kp-task-list">${shown.map(renderTaskRow).join('')}</div>` : ''}
          </section>`;
      }).join('') || '<p class="ui-empty">ไม่พบสมาชิกที่ค้นหา</p>'}
    </div>
    ${!q && unassigned.length ? `
      <section class="ui-card kp-member-card" style="margin-top:12px">
        <div class="kp-member-head">
          <div class="kp-member-ident" style="cursor:default">
            <span class="ui-avatar"><i data-lucide="inbox" style="width:16px;height:16px"></i></span>
            <span class="kp-member-info">
              <b>ยังไม่ระบุผู้รับผิดชอบ</b>
              <small>${unassigned.length} งาน — แตะที่งานเพื่อระบุคนทำ</small>
            </span>
          </div>
        </div>
        <div class="kp-task-list">${unassigned.map(renderTaskRow).join('')}</div>
      </section>` : ''}`;
  initIcons();
}

function setKanbanPersonSearch(q) {
  _kanbanPersonSearch = q || '';
  _renderKanbanPeopleBody();
}
window.setKanbanPersonSearch = setKanbanPersonSearch;

function renderKanbanPeopleView() {
  const box = $('kanbanPeopleView');
  if (!box) return;
  const canCreate = _boardMeta.can_create_card;
  const { myUser, myLow, allEntries, membersMap } = _buildKanbanPeopleData();

  // Mode B: Focused Personal Kanban Board for ONE specific member
  if (_kanbanSelectedPerson) {
    const person = membersMap.get(_kanbanSelectedPerson.toLowerCase()) || {
      username: _kanbanSelectedPerson,
      display_name: _kanbanSelectedPerson,
      avatar_url: '',
      department: '',
    };
    const pLow = person.username.toLowerCase();
    const canDragAny = _board.some(c => (c.cards || []).some(card => _cardHasAssignee(card, pLow) && card.can_edit !== false));
    const colRows = _board.map((col, i) => ({
      col,
      i,
      stage: kanbanStage(col, i),
      cards: (col.cards || []).filter(card => _cardHasAssignee(card, pLow)),
    }));
    if (colRows.length && !colRows.some(x => Number(x.col.id) === Number(_kanbanPersonColId))) {
      const firstWith = colRows.find(x => x.cards.length > 0) || colRows[0];
      _kanbanPersonColId = Number(firstWith.col.id);
    }
    const openCount = allEntries.filter(e => _cardHasAssignee(e.card, pLow) && !e.done).length;
    const totalCount = allEntries.filter(e => _cardHasAssignee(e.card, pLow)).length;

    box.innerHTML = `
      <div class="kp-focus-bar">
        <div class="kp-focus-top">
          <button type="button" class="ui-icon" onclick="selectKanbanPerson('')" title="กลับไปดูทุกคน" aria-label="กลับไปดูทุกคน"><i data-lucide="arrow-left"></i></button>
          <span class="ui-avatar">${faceHtml(person.avatar_url, person.display_name)}</span>
          <div class="kp-focus-info">
            <b>${escHtml(person.display_name)}${pLow === myLow ? ' <small>(คุณ)</small>' : ''}</b>
            <small>${escHtml([person.department, `ค้าง ${openCount} · ทั้งหมด ${totalCount}`].filter(Boolean).join(' · '))}</small>
          </div>
          ${canCreate && _board.length ? `<button type="button" class="ui-btn main kp-assign-btn" onclick="openKanbanCard(null, ${_board[0].id}, '${_jsq(person.username)}')"><i data-lucide="plus"></i>ให้งาน</button>` : ''}
        </div>
      </div>
      <div class="kb-stage-tabs" role="tablist" aria-label="เลือกสถานะงานของ ${escHtml(person.display_name)}">
        ${colRows.map(({ col, stage, cards }) => {
          const active = Number(col.id) === Number(_kanbanPersonColId);
          return `
            <button type="button" class="kb-stage-tab ${stage}${active ? ' active' : ''}" role="tab" aria-selected="${active ? 'true' : 'false'}" onclick="selectKanbanPersonCol(${Number(col.id)})">
              <i class="kc-dot" aria-hidden="true"></i>
              <span>${escHtml(col.title)}</span>
              <small>${cards.length}</small>
            </button>`;
        }).join('')}
      </div>
      <div class="kp-personal-board">
        ${colRows.map(({ col, stage, cards }) => {
          const isMobActive = Number(col.id) === Number(_kanbanPersonColId);
          return `
            <section class="kanban-col ${stage}${isMobActive ? ' mob-active' : ''}">
              <header>
                <h2><i class="kc-dot" aria-hidden="true"></i>${escHtml(col.title)}<span class="kc-count">${cards.length}</span></h2>
              </header>
              <div class="kanban-cards-list" data-col-id="${col.id}" data-empty="${canCreate ? 'ยังไม่มีงาน กดเพิ่มงานด้านล่าง' : (canDragAny ? 'ลากงานมาวางตรงนี้' : 'ยังไม่มีงาน')}">${cards.map(kanbanCardHtml).join('')}</div>
              ${canCreate ? `<button type="button" class="ui-act" onclick="openKanbanCard(null, ${col.id}, '${_jsq(person.username)}')"><i data-lucide="plus"></i>เพิ่มงานให้ ${escHtml(person.display_name)}</button>` : ''}
            </section>`;
        }).join('')}
      </div>`;
    initIcons();
    if (typeof Sortable !== 'undefined') {
      box.querySelectorAll('.kanban-cards-list').forEach(list => new Sortable(list, {
        group: 'kanban-person',
        animation: 150,
        delay: 200,
        delayOnTouchOnly: true,
        emptyInsertThreshold: 40,
        filter: '.kanban-locked',
        preventOnFilter: false,
        onMove: evt => !evt.dragged?.classList.contains('kanban-locked'),
        onEnd: dropKanbanCard,
      }));
    }
    return;
  }

  // Mode A: All-Members Overview (toolbar stays mounted so Thai IME search never loses focus!)
  const myOpenCount = myLow ? allEntries.filter(e => _cardHasAssignee(e.card, myLow) && !e.done).length : 0;
  box.innerHTML = `
    <div class="kp-toolbar">
      <div class="ui-search kp-search-box">
        <i data-lucide="search"></i>
        <input class="ui-input" id="kanbanPersonSearchInput" type="search" value="${escHtml(_kanbanPersonSearch)}" placeholder="ค้นหาชื่อสมาชิก..." aria-label="ค้นหาสมาชิก" oninput="setKanbanPersonSearch(this.value)">
      </div>
      <div class="kp-toolbar-actions">
        ${myUser ? `<button type="button" class="ui-btn kp-me-btn" onclick="selectKanbanPerson('${_jsq(myUser)}')"><i data-lucide="user"></i>งานของฉัน (${myOpenCount})</button>` : ''}
        <label class="ui-check kp-hide-done"><input type="checkbox" ${_kanbanHideDone ? 'checked' : ''} onchange="_kanbanHideDone = this.checked; _renderKanbanPeopleBody()">ซ่อนที่เสร็จ</label>
      </div>
    </div>
    <div id="kpMembersBody"></div>`;
  _renderKanbanPeopleBody();
}
window.renderKanbanPeopleView = renderKanbanPeopleView;

// เมนูของคอลัมน์: งานที่ทำครั้งคราวอยู่ที่นี่ หน้ากระดานเหลือแค่งาน
function kanbanColumnMenu(btn, id) {
  const i = _board.findIndex(c => c.id === id), col = _board[i];
  if (!col || (col.can_manage ?? _boardMeta.can_manage_columns) === false) return;
  openMenu(btn, [
    ...(_boardMeta.can_create_card ? [['plus', 'เพิ่มงานในคอลัมน์นี้', () => openKanbanCard(null, id)]] : []),
    ['pencil', 'เปลี่ยนชื่อ', () => openKanbanColumn(id)],
    ['columns-3', 'เพิ่มคอลัมน์ทางขวา', () => openKanbanColumn(null, id)],
    ...(i > 0 ? [['arrow-left', 'ย้ายไปทางซ้าย', () => moveKanbanColumn(i, i - 1)]] : []),
    ...(i < _board.length - 1 ? [['arrow-right', 'ย้ายไปทางขวา', () => moveKanbanColumn(i, i + 1)]] : []),
    ['trash-2', 'ลบคอลัมน์', () => deleteKanbanColumn(col)],
  ]);
}

async function saveKanbanOrder(ids) {
  await apiSend('/api/kanban/columns/reorder', 'POST', { order: ids.map((id, position) => ({ id, position })) });
}

async function moveKanbanColumn(from, to) {
  const ids = _board.map(c => c.id);
  ids.splice(to, 0, ids.splice(from, 1)[0]);
  try { await saveKanbanOrder(ids); } catch (e) { toast(e.message, 'error'); }
  loadKanbanBoard();
}

async function deleteKanbanColumn(col) {
  const n = (col.cards || []).length;
  if (!await askFirst(`ลบคอลัมน์ "${col.title}"${n ? ` และงานทั้งหมด ${n} งาน` : ''}?`)) return false;
  try { await apiSend(`/api/kanban/columns/${col.id}`, 'DELETE'); } catch (e) { toast(e.message, 'error'); return false; }
  loadKanbanBoard();
}

async function dropKanbanCard({ item, from, to, newIndex, oldIndex }) {
  if (item.classList.contains('kanban-locked')) { loadKanbanBoard(); return; }
  if (from === to && newIndex === oldIndex) return;
  await moveKanbanCard(item.dataset.cardId, to.dataset.colId, newIndex, from !== to).catch(e => toast(`ย้ายงานไม่สำเร็จ: ${e.message}`, 'error'));
  loadKanbanBoard();
}

function moveKanbanCard(id, colId, position, changedColumn) {
  const body = { column_id: colId, position };
  if (changedColumn) body.is_done = isDoneColumn(_board.find(c => c.id == colId)) ? 1 : 0;
  return apiSend(`/api/kanban/cards/${id}/move`, 'POST', body);
}

// id = เปลี่ยนชื่อคอลัมน์นั้น, ไม่มี id = เพิ่มคอลัมน์ใหม่ (afterId = วางทางขวาของคอลัมน์นั้น ไม่ระบุ = ท้ายสุด)
function openKanbanColumn(id, afterId) {
  const col = _board.find(c => c.id === id);
  openNameModal(col ? 'เปลี่ยนชื่อคอลัมน์' : 'เพิ่มคอลัมน์', 'ชื่อคอลัมน์', col?.title || '', async title => {
    if (col) await apiSend(`/api/kanban/columns/${id}`, 'PUT', { title });
    else {
      const payload = { title };
      if (_activeKanbanBoardId) payload.board_id = _activeKanbanBoardId;
      const { id: newId } = await apiSend('/api/kanban/columns', 'POST', payload);
      const at = _board.findIndex(c => c.id === afterId);
      if (newId && at > -1 && at < _board.length - 1) {
        const ids = _board.map(c => c.id);
        ids.splice(at + 1, 0, newId);
        await saveKanbanOrder(ids);
      }
    }
    loadKanbanBoard();
  }, col && { removeText: 'ลบคอลัมน์', remove: () => deleteKanbanColumn(col) });
}

function _mountKanbanCommentsWidget(container, cardId) {
  if (!container || !cardId) return;
  const listEl = container.querySelector('#kcCommentsList');
  const inputEl = container.querySelector('#kcCommentInput');
  const sendBtn = container.querySelector('#kcCommentSendBtn');
  const fmtTime = ts => {
    if (!ts) return '';
    try {
      const d = typeof serverDate === 'function' ? serverDate(ts) : new Date(ts);
      return isNaN(d) ? ts : d.toLocaleString('th-TH', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
    } catch { return ts; }
  };
  const renderList = comments => {
    if (!listEl) return;
    if (!comments || !comments.length) {
      listEl.innerHTML = '<p class="kc-sub-empty">ยังไม่มีข้อความอัปเดตความคืบหน้า</p>';
      return;
    }
    listEl.innerHTML = comments.map(cm => `
      <div class="kc-cmt-item">
        <span class="ui-avatar">${faceHtml(cm.avatar_url, cm.display_name || cm.username)}</span>
        <div class="kc-cmt-body">
          <div class="kc-cmt-head"><b>${escHtml(cm.display_name || cm.username)}</b><small>${escHtml(fmtTime(cm.created_at))}</small></div>
          <p>${escHtml(cm.content)}</p>
        </div>
      </div>`).join('');
  };
  apiFetch(`/api/kanban/cards/${Number(cardId)}/comments`)
    .then(res => renderList(res?.comments || []))
    .catch(() => { if (listEl) listEl.innerHTML = '<p class="kc-sub-empty">โหลดข้อความไม่สำเร็จ</p>'; });

  if (sendBtn && inputEl) {
    const submit = async () => {
      const content = inputEl.value.trim();
      if (!content) return;
      sendBtn.disabled = true;
      try {
        await apiSend(`/api/kanban/cards/${Number(cardId)}/comments`, 'POST', { content });
        inputEl.value = '';
        const res = await apiFetch(`/api/kanban/cards/${Number(cardId)}/comments`);
        renderList(res?.comments || []);
        loadKanbanBoard();
      } catch (e) {
        toast(e.message || 'ส่งข้อความไม่สำเร็จ', 'error');
      } finally {
        sendBtn.disabled = false;
      }
    };
    sendBtn.onclick = submit;
    inputEl.addEventListener('keydown', e => {
      if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); submit(); }
    });
  }
}

async function openKanbanCard(id, colId = _board[0]?.id, prefillAssignee = '') {
  if (!id && !_boardMeta.can_create_card) {
    toast('คุณไม่มีสิทธิ์เพิ่มงานในกระดานนี้', 'error');
    return;
  }
  const allUsers = await loadTeamUsers().catch(() => []);
  const isPrivateBoard = _activeKanbanBoard && _activeKanbanBoard.visibility === 'members';
  const boardMemberSet = isPrivateBoard
    ? new Set((_activeKanbanBoard.members || []).map(u => String(u).trim().toLowerCase()))
    : null;
  const users = boardMemberSet
    ? allUsers.filter(u => boardMemberSet.has(String(u.username || '').trim().toLowerCase()))
    : allUsers;
  const c = id ? findCard(id) : { column_id: colId, priority: 'medium', assignee: prefillAssignee || '', checklist: [] };
  if (!c) return;
  const col = _board.find(x => x.id == c.column_id), index = (col?.cards || []).indexOf(c);
  if (id && c.can_edit === false) {
    const prioText = { high: 'สำคัญมาก', medium: 'ปกติ', low: 'น้อย' }[c.priority] || 'ปกติ';
    const people = (c.assignee || '').split(',').map(a => a.trim()).filter(Boolean)
      .map(u => allUsers.find(x => String(x.username || '').toLowerCase() === u.toLowerCase()) || { display_name: u });
    const cl = Array.isArray(c.checklist) ? c.checklist : [];
    const clHtml = cl.length ? `
      <div class="kc-section">
        <b>งานย่อย (${cl.filter(x => x.done).length}/${cl.length})</b>
        <div class="kc-cl-list">${cl.map(it => `<div class="kc-cl-row"><i data-lucide="${it.done ? 'check-square' : 'square'}"></i><span class="${it.done ? 'done' : ''}">${escHtml(it.text)}</span></div>`).join('')}</div>
      </div>` : '';
    const commentsHtml = `
      <div class="kc-section" id="kcCommentsWrap">
        <b>อัปเดตความคืบหน้า</b>
        <div id="kcCommentsList" class="kc-cmt-list"><p class="kc-sub-empty">กำลังโหลด...</p></div>
        <div class="kc-cmt-compose">
          <input class="ui-input" id="kcCommentInput" maxlength="1000" placeholder="พิมพ์อัปเดตความคืบหน้างานนี้...">
          <button type="button" class="ui-btn main" id="kcCommentSendBtn">ส่ง</button>
        </div>
      </div>`;
    openInfoModal(c.title || 'รายละเอียดงาน', [
      `<div class="kc-info-meta">
        <span><b>สถานะ:</b> ${escHtml(col?.title || '-')}${c.is_done ? ' · เสร็จแล้ว' : ''}</span>
        <span><b>ความสำคัญ:</b> ${escHtml(prioText)}</span>
        ${c.due_date ? `<span><b>กำหนดส่ง:</b> ${escHtml(shortDate(c.due_date))}</span>` : ''}
        ${c.labels ? `<span><b>ป้ายกำกับ:</b> ${escHtml(c.labels)}</span>` : ''}
      </div>`,
      c.description ? `<p class="doc-text">${escHtml(c.description)}</p>` : '',
      people.length ? `<div class="kc-info-people"><b>ผู้รับผิดชอบ</b><div class="kc-foot">${people.map(p => `<span class="kc-chip"><span class="ui-avatar">${faceHtml(p.avatar_url, p.display_name)}</span>${escHtml(p.display_name || p.username)}</span>`).join('')}</div></div>` : '',
      clHtml,
      commentsHtml,
      `<p class="kc-readonly-note"><i data-lucide="lock"></i>ดูอย่างเดียว — ผู้ดูแลตั้งค่าสิทธิ์ไม่ให้คุณแก้ไขหรือย้ายงานนี้</p>`,
    ].filter(Boolean).join(''));
    const wrap = document.querySelector('.ui-modal:last-of-type #kcCommentsWrap');
    if (wrap) _mountKanbanCommentsWidget(wrap, id);
    return;
  }

  const chosenLow = new Set((c.assignee || '').split(',').map(a => a.trim().toLowerCase()).filter(Boolean));
  const opt = (v, t, now) => `<option value="${v}" ${v == now ? 'selected' : ''}>${escHtml(t)}</option>`;
  const prefillUser = prefillAssignee ? allUsers.find(u => String(u.username || '').toLowerCase() === String(prefillAssignee).toLowerCase()) : null;
  const modalTitle = id ? 'แก้ไขงาน' : (prefillUser ? `มอบหมายงานให้ ${prefillUser.display_name || prefillUser.username}` : 'เพิ่มงาน');
  const checklistState = (Array.isArray(c.checklist) ? c.checklist : []).map((it, i) => ({
    id: it.id || `s${Date.now()}_${i}`,
    text: String(it.text || ''),
    done: !!it.done,
  }));

  const form = openFormModal(modalTitle, `
    <label>ชื่องาน<input class="ui-input" name="title" required value="${escHtml(c.title)}"></label>
    <label>รายละเอียด<textarea class="ui-input" name="description">${escHtml(c.description)}</textarea></label>
    <div class="ui-form half">
      <label>คอลัมน์<select class="ui-input" name="column_id">${_board.map(x => opt(x.id, x.title, c.column_id)).join('')}</select></label>
      ${id ? `<label>ลำดับในคอลัมน์<select class="ui-input" name="position">${col.cards.map((_, i) => opt(i, String(i + 1), index)).join('')}</select></label>` : ''}
      <label>กำหนดส่ง<input class="ui-input" type="date" name="due_date" value="${escHtml(c.due_date)}"></label>
      <label>ความสำคัญ<select class="ui-input" name="priority">${opt('low', 'น้อย', c.priority)}${opt('medium', 'ปกติ', c.priority)}${opt('high', 'สำคัญมาก', c.priority)}</select></label>
    </div>
    <label>ป้ายกำกับ<input class="ui-input" name="labels" value="${escHtml(c.labels)}" placeholder="เช่น รออนุมัติ, ลูกค้าใหม่"></label>
    <div>
      <label for="kanbanPeople">ผู้รับผิดชอบ <small style="color:var(--muted);font-weight:400">(แจ้งเตือนผ่านแอปและ LINE อัตโนมัติ)</small></label>
      <input class="ui-input" id="kanbanPeople" placeholder="พิมพ์เพื่อค้นหาชื่อ" oninput="filterChecks(this)">
      <div class="ui-checks">${users.map(u => `
        <label class="ui-check"><input type="checkbox" name="assignee" value="${escHtml(u.username)}" ${chosenLow.has(String(u.username || '').toLowerCase()) ? 'checked' : ''}>${escHtml(u.display_name || u.username)}</label>`).join('')}
      </div>
    </div>
    <div class="kc-section" id="kcChecklistWrap">
      <div style="display:flex;align-items:center;justify-content:space-between;gap:8px">
        <label style="margin:0;font-weight:600">งานย่อย (Checklist)</label>
        <small id="kcChecklistCounter" style="color:var(--muted)"></small>
      </div>
      <div id="kcChecklistList" class="kc-cl-list"></div>
      <div class="kc-cmt-compose">
        <input type="text" class="ui-input" id="kcChecklistNewInput" maxlength="200" placeholder="เพิ่มรายการงานย่อยแล้วกด Enter...">
        <button type="button" class="ui-btn" id="kcChecklistAddBtn"><i data-lucide="plus"></i>เพิ่ม</button>
      </div>
    </div>
    <label class="ui-check"><input type="checkbox" name="is_done" ${c.is_done ? 'checked' : ''}>งานนี้เสร็จแล้ว</label>
    ${id ? `
      <div class="kc-section" id="kcCommentsWrap">
        <label style="margin:0;font-weight:600">อัปเดตความคืบหน้า (แจ้งเตือนทีมอัตโนมัติ)</label>
        <div id="kcCommentsList" class="kc-cmt-list"><p class="kc-sub-empty">กำลังโหลด...</p></div>
        <div class="kc-cmt-compose">
          <input type="text" class="ui-input" id="kcCommentInput" maxlength="1000" placeholder="พิมพ์อัปเดตความคืบหน้า เช่น ส่งให้ลูกค้าแล้ว...">
          <button type="button" class="ui-btn" id="kcCommentSendBtn">ส่งอัปเดต</button>
        </div>
      </div>` : ''}
    ${id && c.can_delete === false ? '<p class="kc-readonly-note" style="margin-top:4px"><i data-lucide="lock"></i>การลบงานต้องได้รับสิทธิ์จากผู้ดูแลองค์กรก่อน</p>' : ''}`,
  async f => {
    const { column_id, position, ...data } = Object.fromEntries(new FormData(f));
    data.assignee = new FormData(f).getAll('assignee').join(',');
    data.is_done = f.elements.is_done.checked ? 1 : 0;
    data.checklist = checklistState.filter(x => x.text.trim());
    if (!id) {
      await apiSend('/api/kanban/cards', 'POST', { ...data, column_id });
      toast(data.assignee ? 'เพิ่มงานและส่งแจ้งเตือนผู้รับผิดชอบแล้ว' : 'เพิ่มงานเรียบร้อยแล้ว', 'success');
    } else {
      await apiSend(`/api/kanban/cards/${id}`, 'PUT', data);
      const moved = column_id != c.column_id;
      if (moved || position != index) await moveKanbanCard(id, column_id, moved ? 0 : position, moved);
    }
    loadKanbanBoard();
  }, {
    wide: !!id,
    ...((id && c.can_delete === true) ? {
      removeText: 'ลบงาน',
      remove: async () => {
        if (!await askFirst(`ลบงาน "${c.title}"?`)) return false;
        await apiSend(`/api/kanban/cards/${id}`, 'DELETE');
        loadKanbanBoard();
      },
    } : {}),
  });

  // Wire interactive Checklist
  const clListEl = form.querySelector('#kcChecklistList');
  const clCounterEl = form.querySelector('#kcChecklistCounter');
  const clInput = form.querySelector('#kcChecklistNewInput');
  const clAddBtn = form.querySelector('#kcChecklistAddBtn');
  const renderChecklist = () => {
    const doneCnt = checklistState.filter(x => x.done).length;
    if (clCounterEl) clCounterEl.textContent = checklistState.length ? `เสร็จ ${doneCnt}/${checklistState.length}` : '';
    if (!clListEl) return;
    clListEl.innerHTML = checklistState.map((it, idx) => `
      <div class="kc-cl-row">
        <label class="ui-check grow" style="margin:0"><input type="checkbox" data-cl-toggle="${idx}" ${it.done ? 'checked' : ''}><span class="${it.done ? 'done' : ''}">${escHtml(it.text)}</span></label>
        <button type="button" class="ui-icon" data-cl-rm="${idx}" title="ลบรายการย่อย" aria-label="ลบรายการย่อย"><i data-lucide="x"></i></button>
      </div>`).join('');
    clListEl.querySelectorAll('[data-cl-toggle]').forEach(cb => {
      cb.onchange = () => {
        checklistState[Number(cb.dataset.clToggle)].done = cb.checked;
        renderChecklist();
      };
    });
    clListEl.querySelectorAll('[data-cl-rm]').forEach(btn => {
      btn.onclick = () => {
        checklistState.splice(Number(btn.dataset.clRm), 1);
        renderChecklist();
      };
    });
    initIcons();
  };
  const addChecklistItem = () => {
    const txt = (clInput?.value || '').trim();
    if (!txt) return;
    checklistState.push({ id: `s${Date.now()}_${checklistState.length}`, text: txt.slice(0, 200), done: false });
    clInput.value = '';
    renderChecklist();
  };
  if (clAddBtn) clAddBtn.onclick = addChecklistItem;
  if (clInput) clInput.addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); addChecklistItem(); } });
  renderChecklist();

  if (id) _mountKanbanCommentsWidget(form.querySelector('#kcCommentsWrap'), id);
}

function syncKanbanPermForm(form) {
  const mode = form?.querySelector('input[name="edit_mode"]:checked')?.value || 'all';
  const createWrap = $('kanbanPermCreateWrap');
  const usersWrap = $('kanbanPermUsersWrap');
  if (createWrap) createWrap.classList.toggle('hidden', mode !== 'all' && mode !== 'assignee');
  if (usersWrap) usersWrap.classList.toggle('hidden', mode !== 'selected');
  const delMode = form?.querySelector('input[name="delete_mode"]:checked')?.value || 'admin';
  const delUsersWrap = $('kanbanPermDeleteUsersWrap');
  if (delUsersWrap) delUsersWrap.classList.toggle('hidden', delMode === 'admin');
}

async function openKanbanPermissionsModal() {
  const [res, users] = await Promise.all([
    apiFetch('/api/kanban/permissions').catch(() => _boardMeta),
    loadTeamUsers().catch(() => []),
  ]);
  const p = res.permissions || _boardMeta.permissions || { edit_mode: 'all', allowed_users: [], allow_member_create: true, delete_mode: 'admin', delete_allowed_users: [] };
  const mode = p.edit_mode || 'all';
  const delMode = p.delete_mode || 'admin';
  const chosen = new Set((p.allowed_users || []).map(u => String(u).trim().toLowerCase()));
  const delChosen = new Set((p.delete_allowed_users || []).map(u => String(u).trim().toLowerCase()));
  const modes = [
    ['all', 'ทุกคนในองค์กร', 'สมาชิกทุกคนแก้ไขและลากการ์ดได้'],
    ['assignee', 'ผู้สร้างและผู้รับผิดชอบงาน', 'แก้ไขและลากได้เฉพาะการ์ดที่สร้างหรือรับผิดชอบ (ผู้ดูแลแก้ได้ทั้งหมด)'],
    ['selected', 'เฉพาะสมาชิกที่เลือก', 'เฉพาะผู้ดูแลและรายชื่อที่กำหนดด้านล่าง (คนอื่นดูได้อย่างเดียว)'],
    ['admin', 'เฉพาะผู้ดูแลองค์กรเท่านั้น', 'สมาชิกทั่วไปดูได้อย่างเดียว แก้ไขหรือลากการ์ดไม่ได้'],
  ];
  const delModes = [
    ['admin', 'เฉพาะผู้ดูแลองค์กรเท่านั้น (แนะนำ)', 'สมาชิกทั่วไปไม่สามารถลบงานได้จนกว่าผู้ดูแลจะอนุญาต'],
    ['selected', 'เฉพาะสมาชิกที่ได้รับสิทธิ์ลบงาน (+ ผู้ดูแล)', 'อนุญาตให้เฉพาะรายชื่อที่เลือกด้านล่างและผู้ดูแลลบงานได้'],
    ['creator', 'ผู้สร้างงานนั้นเอง (+ ผู้ดูแลและรายชื่อที่เลือก)', 'เจ้าของที่สร้างการ์ดงานลบงานของตัวเองได้'],
  ];
  const renderUserChecks = (name, setObj) => users.length ? users.map(u => {
    const uname = u.username || '';
    const role = u.org_role || u.role || '';
    const isAdm = role === 'admin' || role === 'superadmin';
    return `<label class="ui-check"><input type="checkbox" name="${name}" value="${escHtml(uname)}" ${setObj.has(uname.toLowerCase()) ? 'checked' : ''}>${escHtml(u.display_name || uname)}${isAdm ? ' <small>(ผู้ดูแล)</small>' : ''}</label>`;
  }).join('') : '<p class="ui-empty">ไม่พบรายชื่อสมาชิก</p>';

  openFormModal('ตั้งค่าสิทธิ์กระดานงาน', `
    <div class="kanban-perm-modes" id="kanbanPermModes">
      <label class="kanban-perm-label">ใครสามารถแก้ไขและลากการ์ดได้</label>
      ${modes.map(([v, title, desc]) => `
        <label class="ui-check perm-opt">
          <input type="radio" name="edit_mode" value="${v}" ${mode === v ? 'checked' : ''} onchange="syncKanbanPermForm(this.form)">
          <span><b>${title}</b><small>${desc}</small></span>
        </label>`).join('')}
    </div>
    <div id="kanbanPermCreateWrap" class="${mode === 'all' || mode === 'assignee' ? '' : 'hidden'}">
      <label class="ui-check"><input type="checkbox" name="allow_member_create" ${p.allow_member_create !== false ? 'checked' : ''}>ให้สมาชิกทั่วไปเพิ่มงานใหม่ได้</label>
    </div>
    <div id="kanbanPermUsersWrap" class="${mode === 'selected' ? '' : 'hidden'}">
      <label for="kanbanPermUserSearch">สมาชิกที่มีสิทธิ์แก้ไขและลากการ์ด</label>
      <input class="ui-input" id="kanbanPermUserSearch" placeholder="พิมพ์เพื่อค้นหาชื่อ" oninput="filterChecks(this)">
      <div class="ui-checks">${renderUserChecks('allowed_users', chosen)}</div>
    </div>
    <hr style="border:0;border-top:1px solid var(--line);margin:8px 0">
    <div class="kanban-perm-modes" id="kanbanPermDeleteModes">
      <label class="kanban-perm-label">ใครสามารถลบงานในกระดานได้</label>
      ${delModes.map(([v, title, desc]) => `
        <label class="ui-check perm-opt">
          <input type="radio" name="delete_mode" value="${v}" ${delMode === v ? 'checked' : ''} onchange="syncKanbanPermForm(this.form)">
          <span><b>${title}</b><small>${desc}</small></span>
        </label>`).join('')}
    </div>
    <div id="kanbanPermDeleteUsersWrap" class="${delMode === 'admin' ? 'hidden' : ''}">
      <label for="kanbanPermDelSearch">สมาชิกที่ได้รับสิทธิ์ลบงาน</label>
      <input class="ui-input" id="kanbanPermDelSearch" placeholder="พิมพ์เพื่อค้นหาชื่อ" oninput="filterChecks(this)">
      <div class="ui-checks">${renderUserChecks('delete_allowed_users', delChosen)}</div>
    </div>`,
  async f => {
    const fd = new FormData(f);
    const edit_mode = fd.get('edit_mode') || 'all';
    const allowed_users = fd.getAll('allowed_users');
    const allow_member_create = !!f.elements.allow_member_create?.checked;
    const delete_mode = fd.get('delete_mode') || 'admin';
    const delete_allowed_users = fd.getAll('delete_allowed_users');
    await apiSend('/api/kanban/permissions', 'PUT', {
      edit_mode, allowed_users, allow_member_create, delete_mode, delete_allowed_users,
    });
    toast('บันทึกสิทธิ์กระดานงานแล้ว', 'success');
    loadKanbanBoard();
  });
}

// ช่องค้นหาเหนือรายการติ๊กเลือก
function filterChecks(input) {
  const q = input.value.trim().toLowerCase();
  input.parentElement.querySelectorAll('.ui-checks .ui-check').forEach(l =>
    l.classList.toggle('hidden', !`${l.textContent} ${l.firstElementChild.value}`.toLowerCase().includes(q)));
}

/* ── วิกิ ─────────────────────────────────────────────────── */

let _wikiPage = null;

function showWikiPart(part) {
  ['wikiHome', 'wikiArticle', 'wikiEditor'].forEach(id => $(id).classList.toggle('hidden', id !== part));
  $('view-wiki').scrollTop = 0;
}

async function loadWikiPages() {
  showWikiPart('wikiHome');
  const q = $('wikiSearch').value.trim();
  try {
    await loadTeamUsers().catch(() => {});
    const { pages = [] } = await apiFetch(`/api/wiki/pages${q ? `?q=${encodeURIComponent(q)}` : ''}`);
    $('wikiPagesList').innerHTML = pages.map(p => `
      <button type="button" class="ui-row" onclick="openWikiPage(${p.id})">
        <i data-lucide="file-text"></i>
        <span class="grow"><b>${escHtml(p.title)}</b><small>${escHtml(userName(p.author))} · ${formatRelativeTime(p.updated_at)}</small></span>
      </button>`).join('') || `<p class="ui-empty">${q ? 'ไม่พบบทความที่ตรงกับคำค้น' : 'ยังไม่มีบทความ เขียนเรื่องแรกให้ทีมอ่านได้เลย'}</p>`;
    initIcons();
  } catch (e) {
    $('wikiPagesList').innerHTML = `<p class="ui-empty">เปิดรายการบทความไม่ได้: ${escHtml(e.message)}</p>`;
  }
}

async function openWikiPage(id) {
  try {
    _wikiPage = (await apiSend(`/api/wiki/pages/${id}`)).page;
  } catch (e) {
    return toast(`เปิดบทความไม่ได้: ${e.message}`, 'error');
  }
  $('wikiTitle').textContent = _wikiPage.title;
  $('wikiMeta').textContent = `${userName(_wikiPage.author)} · แก้ไข ${formatRelativeTime(_wikiPage.updated_at)}`;
  $('wikiContent').innerHTML = markdownToHtml(_wikiPage.content || '');
  if (typeof Prism !== 'undefined') Prism.highlightAllUnder($('wikiContent'));
  showWikiPart('wikiArticle');
}

function editWikiPage(isNew) {
  if (isNew) _wikiPage = null;
  const f = $('wikiEditor').elements;
  f.title.value = _wikiPage?.title || '';
  f.content.value = _wikiPage?.content || '';
  showWikiPart('wikiEditor');
  f.title.focus();
}

async function saveWikiPage() {
  const f = $('wikiEditor').elements, body = { title: f.title.value.trim(), content: f.content.value };
  f.save.disabled = true;
  try {
    const res = await apiSend(`/api/wiki/pages${_wikiPage ? `/${_wikiPage.id}` : ''}`, _wikiPage ? 'PUT' : 'POST', body);
    toast('บันทึกบทความแล้ว', 'success');
    await openWikiPage(_wikiPage?.id || res.id);
  } catch (e) {
    toast(`บันทึกไม่สำเร็จ: ${e.message}`, 'error');
  }
  f.save.disabled = false;
}

async function deleteWikiPage() {
  if (!await askFirst(`ลบบทความ "${_wikiPage.title}"?`)) return;
  try {
    await apiSend(`/api/wiki/pages/${_wikiPage.id}`, 'DELETE');
    toast('ลบบทความแล้ว', 'success');
    loadWikiPages();
  } catch (e) {
    toast(`ลบไม่สำเร็จ: ${e.message}`, 'error');
  }
}

async function wikiPdf() {
  const paper = document.createElement('div');
  paper.className = 'paper article';
  paper.innerHTML = `<h1>${escHtml(_wikiPage.title)}</h1>${markdownToHtml(_wikiPage.content || '')}`;
  await document.fonts.ready;
  return html2pdf().set({ margin: 0, filename: `${_wikiPage.title}.pdf`, image: { type: 'jpeg', quality: .95 }, html2canvas: { scale: 2 }, jsPDF: { unit: 'mm', format: 'a4' }, pagebreak: { mode: ['css', 'legacy', 'avoid-all'] } }).from(paper).save();
}

function wikiMenu(btn) {
  const canDel = !!(state.isSuperAdmin || state.isOrgOwner || state.canDeleteKB);
  const items = [
    ['file-down', 'ดาวน์โหลด PDF', () => wikiPdf().catch(() => toast('สร้าง PDF ไม่สำเร็จ ลองใหม่อีกครั้ง', 'error'))],
    ['file-text', 'ดาวน์โหลดข้อความ', () => window.open(`/api/wiki/pages/${_wikiPage.id}/export?format=txt`, '_blank')],
  ];
  if (canDel) items.push(['trash-2', 'ลบบทความ', deleteWikiPage]);
  openMenu(btn, items);
}

/* ── Google Drive ─────────────────────────────────────────── */

function formatBytesTH(n) {
  if (n == null || Number.isNaN(Number(n))) return 'ไม่จำกัด';
  let val = Math.max(0, Number(n));
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let i = 0;
  while (val >= 1024 && i < units.length - 1) { val /= 1024; i++; }
  return i >= 2 ? `${val.toFixed(1)} ${units[i]}` : `${Math.round(val)} ${units[i]}`;
}

function renderDriveQuotaCard(el, q, onlyWhenWarning = false) {
  if (!el) return;
  if (!q || !q.connected) {
    el.classList.add('hidden');
    return;
  }
  const st = q.status || 'ok';
  const isWarn = st === 'warning' || st === 'critical' || st === 'full';
  if (onlyWhenWarning && !isWarn) {
    el.classList.add('hidden');
    return;
  }
  el.classList.remove('hidden', 'dq-warn', 'dq-crit', 'dq-full');
  if (st === 'warning') el.classList.add('dq-warn');
  else if (st === 'critical') el.classList.add('dq-crit');
  else if (st === 'full') el.classList.add('dq-full');

  const pct = q.used_percent != null ? Math.min(100, Math.max(0, Number(q.used_percent))) : null;
  const emailTag = q.google_email ? `<small class="ui-muted">${escHtml(q.google_email)}</small>` : '';
  const trashInfo = (q.usage_in_trash_bytes || 0) >= 10 * 1024 * 1024 ? ` · ถังขยะ ${escHtml(q.trash_human || formatBytesTH(q.usage_in_trash_bytes))}` : '';
  const summary = q.limit_bytes == null
    ? `ใช้ไปแล้ว ${escHtml(q.usage_human || formatBytesTH(q.usage_bytes))} (ไม่จำกัดพื้นที่)`
    : `ใช้ไป ${escHtml(q.usage_human || formatBytesTH(q.usage_bytes))} / ${escHtml(q.limit_human || formatBytesTH(q.limit_bytes))} · <b>เหลือ ${escHtml(q.remaining_human || formatBytesTH(q.remaining_bytes))}</b> (${pct}%)`;
  const iconName = st === 'full' || st === 'critical' ? 'alert-octagon' : st === 'warning' ? 'alert-triangle' : 'hard-drive';

  el.innerHTML = `
    <div class="dq-head">
      <b><i data-lucide="${iconName}"></i>พื้นที่ Google Drive</b>
      <span>${emailTag}</span>
    </div>
    ${pct != null ? `<div class="dq-bar" aria-label="พื้นที่ใช้งาน ${pct}%"><div class="dq-fill" style="width:${pct}%"></div></div>` : ''}
    <div class="dq-meta">
      <span>${summary}${trashInfo}</span>
      <a class="ui-link" href="https://drive.google.com/drive/quota" target="_blank" rel="noopener">จัดการพื้นที่ใน Google Drive ↗</a>
    </div>
    ${q.warning_message ? `<div class="dq-msg">${escHtml(q.warning_message)}</div>` : ''}`;
  if (typeof initIcons === 'function') initIcons();
}

async function loadDriveStorageQuota(forceRefresh = false) {
  const canCheck = !!(state.isSuperAdmin || state.isOrgOwner || state.canViewFinancial || state.canEditKB);
  if (!canCheck) return null;
  try {
    const q = await apiFetch(`/api/drive/storage-quota${forceRefresh ? '?refresh=1' : ''}`);
    if (q && q.ok) {
      state._driveQuota = q;
      renderDriveQuotaCard($('driveQuotaCard'), q, false);
      renderDriveQuotaCard($('kbDriveQuotaAlert'), q, true);
      return q;
    }
  } catch (e) {
    // เงียบไว้ถ้าไม่มีสิทธิ์หรือยังไม่ได้เชื่อม Drive
  }
  return null;
}

async function loadDriveContents(folderId = 'root') {
  if (state.drive.isLoading) return;
  state.drive.isLoading = true;
  loadDriveStorageQuota(false);
  const list = $('driveGrid');
  list.innerHTML = '<p class="ui-empty">กำลังเปิดโฟลเดอร์</p>';
  try {
    const data = await apiSend(`/api/drive/contents?folder_id=${encodeURIComponent(folderId)}`);
    const path = folderId === 'root' ? [] : state.drive.history, at = path.findIndex(h => h.id === folderId);
    state.drive.history = at < 0 ? [...path, { id: folderId, name: folderId === 'root' ? 'ไดรฟ์ขององค์กร' : data.folder_name }] : path.slice(0, at + 1);
    state.drive.currentFolderId = folderId;
    renderDriveContents(data.items || []);
  } catch (e) {
    const connectBtn = (state.isAdmin || state.isOrgAdmin)
      ? `<button type="button" class="ui-btn main" onclick="showView('org'); if (typeof switchOrgTab === 'function') switchOrgTab('connect')">เชื่อมต่อ Google</button>`
      : `<p class="ui-muted">แจ้งผู้ดูแลองค์กรให้เชื่อมต่อ Google ในหน้าจัดการองค์กร</p>`;
    list.innerHTML = `
      <div class="ui-notice">
        ${$('face-no').innerHTML}
        <h2>เปิด Google Drive ไม่ได้</h2>
        <p>${escHtml(e.message)}</p>
        ${connectBtn}
      </div>`;
  }
  state.drive.isLoading = false;
}

const DRIVE_ICONS = [[/folder/, 'folder'], [/image/, 'image'], [/spreadsheet|excel|csv/, 'table-2'], [/presentation|powerpoint/, 'presentation'], [/video/, 'film'], [/audio/, 'music'], [/./, 'file-text']];

function renderDriveContents(items) {
  const path = state.drive.history;
  $('driveBreadcrumbs').innerHTML = path.length < 2 ? '' : path.map((h, i) => i === path.length - 1
    ? `<b>${escHtml(h.name)}</b>` : `<button type="button" class="ui-link" onclick="loadDriveContents('${_jsq(h.id)}')">${escHtml(h.name)}</button><span class="ui-muted">/</span>`).join('');
  $('driveGrid').innerHTML = items.map(f => {
    const type = f.mimeType || '', folder = type.endsWith('.folder');
    const icon = `<i data-lucide="${DRIVE_ICONS.find(([re]) => re.test(type))?.[1] || 'file-text'}"></i>`;
    const name = `<b>${escHtml(f.name)}</b>${f.modifiedTime ? `<small>แก้ไข ${formatRelativeTime(f.modifiedTime)}</small>` : ''}`;
    return `
      <div class="ui-row">
        ${f.thumbnailLink && type.startsWith('image/') ? `<img class="thumb" src="${_safeUrl(f.thumbnailLink)}" alt="">` : icon}
        ${folder ? `<button type="button" class="grow" onclick="loadDriveContents('${_jsq(f.id)}')">${name}</button>` : `<a class="grow" href="${_safeUrl(f.webViewLink)}" target="_blank" rel="noopener">${name}</a>`}
        ${(state.isAdmin || state.isOrgAdmin || state.canViewFinancial) ? `<button type="button" class="ui-icon" onclick="driveMenu(this, '${_jsq(f.id)}', '${_jsq(f.name)}')" title="จัดการไฟล์" aria-label="จัดการ ${escHtml(f.name)}"><i data-lucide="ellipsis"></i></button>` : ''}
      </div>`;
  }).join('') || '<p class="ui-empty">โฟลเดอร์นี้ยังไม่มีไฟล์</p>';
  initIcons();
}

function driveMenu(btn, id, name) {
  const reload = () => loadDriveContents(state.drive.currentFolderId);
  openMenu(btn, [
    ['pencil', 'เปลี่ยนชื่อ', () => openNameModal('เปลี่ยนชื่อไฟล์', 'ชื่อไฟล์', name, new_name => apiSend('/api/drive/rename', 'POST', { file_id: id, new_name }).then(reload))],
    ['trash-2', 'ย้ายไปถังขยะ', async () => await askFirst(`ย้าย "${name}" ไปถังขยะของ Google Drive ใช่ไหม`, 'ย้าย')
      && apiSend('/api/drive/delete', 'POST', { file_id: id }).then(reload, e => toast(`ลบไม่สำเร็จ: ${e.message}`, 'error'))],
  ]);
}

/* ── ช่วยตอบแชทลูกค้า ─────────────────────────────────────── */

async function initReplyAssistantView() {
  const select = $('raForm')?.elements?.file_id;
  if (!select) return;
  const now = select.value;
  const hasKb = !!(state.isSuperAdmin || state.isOrgOwner || state.canViewKB);
  if (!hasKb) {
    select.innerHTML = '<option value="__none__">ไม่ใช้คลังความรู้ (ร่างตอบทั่วไป)</option>';
    select.value = '__none__';
    return;
  }
  const [{ files = [] }, { categories = [] }] = await Promise.all([
    apiFetch('/api/files').catch(() => ({})),
    apiFetch('/api/kb/categories').catch(() => ({})),
  ]);
  const groups = [
    `<optgroup label="ทั่วไป"><option value="">ทุกไฟล์ในคลังความรู้ (ที่ฉันมีสิทธิ์ดู)</option><option value="__none__">ไม่ใช้คลังความรู้ (ร่างตอบทั่วไป)</option></optgroup>`,
  ];
  if (categories.length) {
    groups.push(`<optgroup label="ตามหมวดหมู่เอกสาร">${categories.map(c => `<option value="cat:${escHtml(String(c.id))}">หมวด: ${escHtml(c.name)}</option>`).join('')}</optgroup>`);
  }
  if (files.length) {
    groups.push(`<optgroup label="เฉพาะไฟล์">${files.map(f => `<option value="${escHtml(f.file_id)}">${escHtml(f.name)}</option>`).join('')}</optgroup>`);
  }
  select.innerHTML = groups.join('');
  const validValues = new Set([...select.options].map(o => o.value));
  select.value = validValues.has(now) ? now : '';
}

async function generateAIDraft() {
  const btn = $('raSubmitBtn');
  btn.disabled = true;
  btn.textContent = 'AI กำลังร่างคำตอบ';
  try {
    const body = Object.fromEntries(new FormData($('raForm')));
    body.scope = body.file_id || '';
    const res = await apiSend('/api/reply-assistant/generate', 'POST', body);
    $('raDraft').value = res.draft || '';
    const warnEl = $('raWarning');
    if (warnEl) {
      warnEl.textContent = res.warning || '';
      warnEl.classList.toggle('hidden', !res.warning);
    }
    const srcEl = $('raSources');
    if (srcEl) {
      const srcs = Array.isArray(res.sources) ? res.sources : [];
      if (res.used_kb && srcs.length) {
        srcEl.innerHTML = `<span>อ้างอิงจาก:</span>` + srcs.map(s => `<span class="ui-tag ok">${escHtml(s.name)}${s.location ? ` (${escHtml(s.location)})` : ''}</span>`).join('');
        srcEl.classList.remove('hidden');
      } else {
        srcEl.innerHTML = `<span class="ui-tag">ร่างตอบทั่วไป (ไม่ได้อ้างอิงไฟล์ในคลังความรู้)</span>`;
        srcEl.classList.remove('hidden');
      }
    }
    $('raTips').textContent = res.tips || '';
    $('raTips').classList.toggle('hidden', !res.tips);
    $('raEmpty').classList.add('hidden');
    $('raResult').classList.remove('hidden');
    document.querySelector('#view-reply-assistant .ra-copy').classList.remove('hidden');
    $('raResult').scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  } catch (e) {
    if (e.message !== '__billing_handled__') toast(`ร่างคำตอบไม่สำเร็จ: ${e.message}`, 'error');
  }
  btn.disabled = false;
  btn.innerHTML = `<i data-lucide="sparkles"></i>${$('raResult').classList.contains('hidden') ? 'ร่างคำตอบ' : 'ร่างใหม่'}`;
  initIcons();
}

function copyText(text) {
  navigator.clipboard.writeText(text).then(() => toast('คัดลอกแล้ว', 'success'), () => toast('คัดลอกไม่ได้ เลือกข้อความแล้วคัดลอกเอง', 'error'));
}

/* ── วิเคราะห์ข้อมูล: กราฟและตารางจากไฟล์ CSV ในคลังความรู้ ─── */

const dv = { headers: [], rows: [], view: [], hidden: new Set(), filters: [], sort: null, asc: true, page: 1, type: 'bar', tab: 'chart', chart: null };
const DV_OPS = { contains: 'มีคำว่า', equals: 'เท่ากับ', gt: 'มากกว่า', lt: 'น้อยกว่า' };
const DV_PAGE = 50;
const dvNum = v => parseFloat(String(v ?? '').replace(/,/g, ''));
const dvOptions = now => dv.headers.map(h => `<option ${h === now ? 'selected' : ''}>${escHtml(h)}</option>`).join('');

async function initViz() {
  const select = $('dvFile'), now = select.value;
  try {
    const files = ((await apiFetch('/api/files')).files || []).filter(f => f.type === 'csv');
    select.innerHTML = '<option value="">เลือกไฟล์ข้อมูล</option>' + files.map(f => `<option value="${escHtml(f.file_id)}">${escHtml(f.name)}</option>`).join('');
    select.value = files.some(f => f.file_id === now) ? now : '';
    $('dvNone').classList.toggle('hidden', files.length > 0);
    select.parentElement.classList.toggle('hidden', !files.length);
    if (!select.value && files.length === 1) select.value = files[0].file_id;
    if (select.value !== now || !dv.rows.length) await loadDvFile();
    else renderDv();
  } catch (e) {
    select.parentElement.classList.add('hidden');
    $('dvNone').classList.remove('hidden');
    toast(e.message, 'error');
  }
}

async function loadDvFile() {
  const id = $('dvFile').value;
  if (id === '__local__' && dv._localData) {
    _applyDvDataset(dv._localData.headers, dv._localData.rows);
    return;
  }
  Object.assign(dv, { headers: [], rows: [], hidden: new Set(), filters: [], sort: null, page: 1 });
  $('dvSearch').value = '';
  $('dvAi').textContent = '';
  if (id) {
    try {
      const res = await apiSend(`/api/csv/${id}`);
      dv.headers = res.headers;
      dv.rows = res.data;
    } catch (e) {
      toast(`เปิดไฟล์ไม่ได้: ${e.message}`, 'error');
    }
  }
  _applyDvDataset(dv.headers, dv.rows);
}

function _applyDvDataset(headers, rows) {
  Object.assign(dv, { headers: headers || [], rows: rows || [], hidden: new Set(), filters: [], sort: null, page: 1 });
  $('dvSearch').value = '';
  $('dvAi').textContent = '';
  const numeric = dv.headers.filter(h => dv.rows.slice(0, 20).some(r => !isNaN(dvNum(r[h]))) && dv.rows.slice(0, 20).every(r => !r[h] || /^[-\d.,\s]+$/.test(r[h])));
  $('dvX').innerHTML = dvOptions(dv.headers.find(h => !numeric.includes(h)));
  $('dvY').innerHTML = dvOptions(numeric[0] || dv.headers[1]);
  $('dvBody').classList.toggle('hidden', !dv.headers.length);
  if (dv.headers.length) $('dvNone')?.classList.add('hidden');
  renderDvFilters();
  renderDv();
}

function _parseCsvText(rawText) {
  const text = String(rawText || '').replace(/^\uFEFF/, '');
  const firstLine = text.split(/\r?\n/, 1)[0] || '';
  const delim = (firstLine.split('\t').length > firstLine.split(',').length) ? '\t' : ',';
  const rows = [];
  let row = [], cell = '', inQuotes = false;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i], nxt = text[i + 1];
    if (inQuotes) {
      if (ch === '"' && nxt === '"') { cell += '"'; i++; }
      else if (ch === '"') inQuotes = false;
      else cell += ch;
    } else {
      if (ch === '"') inQuotes = true;
      else if (ch === delim) { row.push(cell.trim()); cell = ''; }
      else if (ch === '\r' || ch === '\n') {
        if (ch === '\r' && nxt === '\n') i++;
        row.push(cell.trim());
        if (row.some(v => v !== '')) rows.push(row);
        row = []; cell = '';
      } else cell += ch;
    }
  }
  row.push(cell.trim());
  if (row.some(v => v !== '')) rows.push(row);
  if (rows.length < 2) return { headers: [], data: [] };
  const headers = rows[0].map((h, idx) => h || `Column_${idx + 1}`);
  const data = rows.slice(1, 5001).map(r => {
    const obj = {};
    headers.forEach((h, idx) => { obj[h] = r[idx] ?? ''; });
    return obj;
  });
  return { headers, data };
}

async function loadDvLocalFile(input) {
  const file = input?.files?.[0];
  if (!file) return;
  try {
    const text = await file.text();
    const { headers, data } = _parseCsvText(text);
    if (!headers.length || !data.length) throw new Error('ไม่พบข้อมูลตารางในไฟล์ (ต้องมีหัวตารางอย่างน้อย 1 แถวและข้อมูล 1 แถว)');
    dv._localData = { name: file.name, headers, rows: data };
    const select = $('dvFile');
    if (select) {
      select.parentElement?.classList.remove('hidden');
      let opt = select.querySelector('option[value="__local__"]');
      if (!opt) {
        opt = document.createElement('option');
        opt.value = '__local__';
        select.prepend(opt);
      }
      opt.textContent = `ไฟล์จากเครื่อง: ${file.name} (${data.length} แถว)`;
      select.value = '__local__';
    }
    _applyDvDataset(headers, data);
    toast(`โหลด "${file.name}" (${data.length} แถว) เรียบร้อย`, 'success');
  } catch (e) {
    toast(e.message || 'อ่านไฟล์ CSV ไม่สำเร็จ', 'error');
  }
  input.value = '';
}

function showDvTab(tab) {
  dv.tab = tab;
  document.querySelectorAll('#dvTabs button').forEach(b => b.classList.toggle('active', b.dataset.tab === tab));
  $('dvChartPart').classList.toggle('hidden', tab !== 'chart');
  $('dvTablePart').classList.toggle('hidden', tab !== 'table');
  renderDv();
}

function renderDvFilters() {
  $('dvFilters').innerHTML = dv.filters.map((f, i) => `
    <div class="dv-filter">
      <select class="ui-input" aria-label="คอลัมน์" onchange="setDvFilter(${i}, 'col', this.value)">${dvOptions(f.col)}</select>
      <select class="ui-input" aria-label="เงื่อนไข" onchange="setDvFilter(${i}, 'op', this.value)">${Object.entries(DV_OPS).map(([k, t]) => `<option value="${k}" ${k === f.op ? 'selected' : ''}>${t}</option>`).join('')}</select>
      <input class="ui-input" aria-label="ค่าที่ต้องการ" placeholder="ค่าที่ต้องการ" value="${escHtml(f.val)}" oninput="setDvFilter(${i}, 'val', this.value)">
      <button type="button" class="ui-icon" onclick="dv.filters.splice(${i}, 1); renderDvFilters(); renderDv()" title="ลบเงื่อนไข" aria-label="ลบเงื่อนไข"><i data-lucide="x"></i></button>
    </div>`).join('');
  initIcons();
}

function setDvFilter(i, key, value) {
  dv.filters[i][key] = value;
  dv.page = 1;
  renderDv();
}

function addDvFilter() {
  dv.filters.push({ col: dv.headers[0], op: 'contains', val: '' });
  renderDvFilters();
}

function renderDv() {
  if (!dv.headers.length) return;
  const q = $('dvSearch').value.trim().toLowerCase(), low = v => String(v ?? '').toLowerCase();
  const tests = {
    contains: (a, b) => low(a).includes(low(b)),
    equals: (a, b) => low(a) === low(b),
    gt: (a, b) => dvNum(a) > dvNum(b),
    lt: (a, b) => dvNum(a) < dvNum(b),
  };
  dv.view = dv.rows.filter(r => dv.filters.every(f => f.val === '' || tests[f.op](r[f.col], f.val)) && (!q || dv.headers.some(h => low(r[h]).includes(q))));
  if (dv.sort) {
    dv.view.sort((a, b) => {
      const x = a[dv.sort], y = b[dv.sort], n = dvNum(x) - dvNum(y);
      return (isNaN(n) ? String(x ?? '').localeCompare(String(y ?? ''), 'th') : n) * (dv.asc ? 1 : -1);
    });
  }
  const all = dv.rows.length.toLocaleString(), found = dv.view.length.toLocaleString();
  $('dvCount').textContent = found === all ? `${all} แถว` : `พบ ${found} จาก ${all} แถว`;
  if (dv.tab === 'chart') renderDvChart();
  else renderDvTable();
}

function fmtDvVal(raw, isNum) {
  const s = String(raw ?? '');
  if (!isNum) return { text: s, title: '' };
  const t = s.trim();
  if (!t || !/^-?[\d,]*\.\d{3,}$/.test(t)) return { text: t, title: '' };
  const n = Number(t.replace(/,/g, ''));
  if (!Number.isFinite(n)) return { text: t, title: '' };
  return {
    text: n.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 }),
    title: `ค่าจริง: ${t}`,
  };
}

function renderDvTable() {
  const cols = dv.headers.filter(h => !dv.hidden.has(h)), pages = Math.max(1, Math.ceil(dv.view.length / DV_PAGE));
  dv.page = Math.min(Math.max(dv.page, 1), pages);
  $('dvColumns').innerHTML = dv.headers.map((h, i) => `<label class="ui-check"><input type="checkbox" ${dv.hidden.has(h) ? '' : 'checked'} onchange="dv.hidden[this.checked ? 'delete' : 'add'](dv.headers[${i}]); renderDvTable()">${escHtml(h)}</label>`).join('');
  const num = new Set(cols.filter(h => dv.rows.some(r => r[h]) && dv.rows.every(r => /^-?[\d,]*\.?\d*$/.test(String(r[h] ?? '').trim()))));
  const useSpacer = cols.length > 0 && cols.length <= 4 && num.has(cols[0]);
  const tableEl = $('dvTable');
  tableEl.innerHTML = `
    <thead><tr>${cols.map(h => `<th class="${num.has(h) ? 'n' : ''}" aria-sort="${dv.sort === h ? (dv.asc ? 'ascending' : 'descending') : 'none'}"><button type="button" class="ui-link" onclick="sortDv(${dv.headers.indexOf(h)})" title="เรียงตาม ${escHtml(h)}">${escHtml(h)}${dv.sort === h ? (dv.asc ? ' ↑' : ' ↓') : ''}</button></th>`).join('')}${useSpacer ? '<th class="dv-fill" aria-hidden="true"></th>' : ''}</tr></thead>
    <tbody>${dv.view.slice((dv.page - 1) * DV_PAGE, dv.page * DV_PAGE).map(r => `<tr>${cols.map(h => {
      const f = fmtDvVal(r[h], num.has(h));
      return `<td class="${num.has(h) ? 'n' : ''}"${f.title ? ` title="${escHtml(f.title)}"` : ''}>${escHtml(f.text)}</td>`;
    }).join('')}${useSpacer ? '<td class="dv-fill"></td>' : ''}</tr>`).join('')}</tbody>`;
  if (tableEl.parentElement) tableEl.parentElement.scrollTop = 0;
  $('dvPage').parentElement.classList.toggle('one', pages === 1);
  $('dvPage').textContent = `หน้า ${dv.page} จาก ${pages}`;
  $('dvPrev').disabled = dv.page === 1;
  $('dvNext').disabled = dv.page === pages;
}

function sortDv(i) {
  const h = dv.headers[i];
  dv.asc = dv.sort === h ? !dv.asc : true;
  dv.sort = h;
  renderDv();
}

function exportDv() {
  const cols = dv.headers.filter(h => !dv.hidden.has(h)), cell = v => `"${String(v ?? '').replace(/"/g, '""')}"`;
  saveBlob(new Blob(['﻿' + [cols, ...dv.view.map(r => cols.map(h => r[h]))].map(r => r.map(cell).join(',')).join('\r\n')], { type: 'text/csv;charset=utf-8' }), 'data.csv');
}

function saveBlob(blob, name) {
  const a = Object.assign(document.createElement('a'), { href: URL.createObjectURL(blob), download: name });
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 10000);
}

// จำนวนแท่งมากเกินจะอ่านออก: วงกลมรวมส่วนเล็กเป็น "อื่นๆ" แท่งและเส้นเฉลี่ยเป็นช่วง
function dvPoints(points) {
  if (dv.type === 'pie' && points.length > 7) {
    points.sort((a, b) => b[1] - a[1]);
    points = [...points.slice(0, 6), [`อื่นๆ (${points.length - 6} รายการ)`, points.slice(6).reduce((s, p) => s + p[1], 0)]];
  } else if (points.length > 50) {
    const size = Math.ceil(points.length / 50), out = [];
    for (let i = 0; i < points.length; i += size) {
      const part = points.slice(i, i + size);
      out.push([part.length > 1 ? `${part[0][0]} ถึง ${part.at(-1)[0]}` : part[0][0], part.reduce((s, p) => s + p[1], 0) / part.length]);
    }
    points = out;
  }
  return points;
}

function renderDvChart() {
  // รวมยอดของหัวข้อที่ซ้ำกัน
  const x = $('dvX').value, y = $('dvY').value, sums = new Map();
  dv.view.forEach(r => { const k = String(r[x] ?? ''), v = dvNum(r[y]); if (!isNaN(v)) sums.set(k, (sums.get(k) || 0) + v); });
  const all = [...sums.values()];
  const fmt = v => v.toLocaleString('th-TH', { maximumFractionDigits: 2 });
  const sum = all.reduce((a, b) => a + b, 0);
  $('dvNums').innerHTML = [['รวม', sum], ['เฉลี่ย', sum / all.length], ['มากที่สุด', all.reduce((a, b) => Math.max(a, b), -Infinity)], ['น้อยที่สุด', all.reduce((a, b) => Math.min(a, b), Infinity)]]
    .map(([t, v]) => `<div><small>${t}</small><b>${all.length ? fmt(v) : '-'}</b></div>`).join('');
  dv.chart?.destroy();
  dv.chart = null;
  $('dvCanvas').parentElement.classList.toggle('hidden', !all.length);
  $('dvNoNumbers').classList.toggle('hidden', all.length > 0);
  if (!all.length || typeof Chart === 'undefined') return;
  const css = getComputedStyle($('view-viz')), ink = n => css.getPropertyValue(n).trim();
  const dark = document.documentElement.classList.contains('dark'), pie = dv.type === 'pie', points = dvPoints([...sums]);
  const blue = dark ? '#338ced' : '#257de0';
  const slices = dark ? ['#338ced', '#e76624', '#00a888', '#d28e05', '#e24d8b', '#0aac23', '#6c7585'] : ['#257de0', '#f47230', '#00b894', '#f2a600', '#ee7fac', '#008a17', '#868f9f'];
  const font = { family: getComputedStyle(document.body).fontFamily, size: 13 };
  dv.chart = new Chart($('dvCanvas'), {
    type: dv.type,
    data: {
      labels: points.map(p => p[0]),
      datasets: [{
        label: y, data: points.map(p => p[1]),
        backgroundColor: pie ? slices : blue, borderColor: pie ? ink('--card') : blue,
        borderWidth: pie || dv.type === 'line' ? 2 : 0, borderRadius: pie ? 0 : 4, maxBarThickness: 48, pointRadius: points.length > 30 ? 0 : 4, pointHitRadius: 16,
      }],
    },
    options: {
      responsive: true, maintainAspectRatio: false, animation: false,
      interaction: pie ? {} : { mode: 'index', intersect: false },
      plugins: {
        legend: { display: pie, position: innerWidth < 640 ? 'bottom' : 'right', labels: { color: ink('--text'), font, boxWidth: 12 } },
        tooltip: { titleFont: font, bodyFont: font, callbacks: { label: c => ` ${y}: ${fmt(c.raw)}` } },
      },
      scales: pie ? {} : {
        x: { grid: { display: false }, ticks: { color: ink('--muted'), font, maxRotation: 40, autoSkip: true, maxTicksLimit: innerWidth < 640 ? 5 : 14, callback(v) { const t = this.getLabelForValue(v); return t.length > 18 ? `${t.slice(0, 17)}…` : t; } } },
        y: { beginAtZero: true, border: { display: false }, grid: { color: ink('--line') }, ticks: { color: ink('--muted'), font, callback: fmt } },
      },
    },
  });
}

function setDvType(type) {
  dv.type = type;
  document.querySelectorAll('#dvTypes button').forEach(b => b.classList.toggle('active', b.dataset.type === type));
  renderDvChart();
}

function saveDvChart() {
  const c = $('dvCanvas'), out = Object.assign(document.createElement('canvas'), { width: c.width, height: c.height }), g = out.getContext('2d');
  g.fillStyle = getComputedStyle($('view-viz')).getPropertyValue('--card');
  g.fillRect(0, 0, out.width, out.height);
  g.drawImage(c, 0, 0);
  out.toBlob(b => saveBlob(b, 'chart.png'));
}

async function explainDv(btn) {
  btn.disabled = true;
  try {
    await streamAi(`สรุปประเด็นสำคัญ 3 ถึง 5 ข้อจากข้อมูลนี้เป็นภาษาไทยที่อ่านง่าย\n${dv.view.slice(0, 30).map(r => JSON.stringify(r)).join('\n')}`, $('dvAi'));
  } catch (e) {
    $('dvAi').textContent = e.message;
  }
  btn.disabled = false;
}

new MutationObserver(() => { if (dv.chart && state.currentView === 'viz') renderDvChart(); }).observe(document.documentElement, { attributeFilter: ['class'] });
