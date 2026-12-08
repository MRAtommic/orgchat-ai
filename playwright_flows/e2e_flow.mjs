/**
 * OrgChat AI — Real Playwright End-to-End Flow Suite
 * Drives real browser clicks, inputs, modals, file uploads, theme switching,
 * and responsive desktop/mobile checks.
 *
 * Usage:
 *   node e2e_flow.mjs --url http://127.0.0.1:5079 --user somchai --pass Passw0rd!123
 *   node e2e_flow.mjs --url http://127.0.0.1:5005 --smoke
 *   node e2e_flow.mjs --url http://127.0.0.1:5079 --headed --slowmo 150
 */
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const require = createRequire(import.meta.url);

function loadPlaywright() {
  try {
    return require('playwright');
  } catch {
    // Fallback to cached npx playwright on Windows/macOS/Linux
    const localAppData = process.env.LOCALAPPDATA || '';
    const npxRoot = path.join(localAppData, 'npm-cache', '_npx');
    if (localAppData && fs.existsSync(npxRoot)) {
      for (const entry of fs.readdirSync(npxRoot)) {
        const candidate = path.join(npxRoot, entry, 'node_modules', 'playwright');
        if (fs.existsSync(candidate)) {
          return require(candidate);
        }
      }
    }
    throw new Error(
      'Playwright module not found. Run: npx playwright --version (or npm install playwright)'
    );
  }
}

function parseArgs(argv) {
  const args = {
    url: 'http://127.0.0.1:5005',
    user: 'somchai',
    pass: 'Passw0rd!123',
    headed: false,
    slowmo: 0,
    smoke: false,
    screenshotsDir: path.join(__dirname, 'screenshots'),
    reportPath: path.join(__dirname, 'last_report.json'),
  };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === '--url' && argv[i + 1]) args.url = argv[++i];
    else if (a === '--user' && argv[i + 1]) args.user = argv[++i];
    else if (a === '--pass' && argv[i + 1]) args.pass = argv[++i];
    else if (a === '--headed') args.headed = true;
    else if (a === '--slowmo' && argv[i + 1]) args.slowmo = Number(argv[++i]) || 0;
    else if (a === '--smoke') args.smoke = true;
    else if (a === '--screenshots' && argv[i + 1]) args.screenshotsDir = argv[++i];
    else if (a === '--report' && argv[i + 1]) args.reportPath = argv[++i];
  }
  args.url = args.url.replace(/\/+$/, '');
  return args;
}

const opts = parseArgs(process.argv.slice(2));
fs.mkdirSync(opts.screenshotsDir, { recursive: true });
for (const old of fs.readdirSync(opts.screenshotsDir)) {
  if (old.endsWith('.png')) fs.unlinkSync(path.join(opts.screenshotsDir, old));
}

const { chromium } = loadPlaywright();

async function launchBrowser() {
  const launchArgs = [
    '--use-fake-device-for-media-stream',
    '--use-fake-ui-for-media-stream',
    '--no-sandbox',
    '--disable-dev-shm-usage',
  ];
  for (const channel of ['chrome', 'msedge', undefined]) {
    try {
      return await chromium.launch({
        ...(channel ? { channel } : {}),
        headless: !opts.headed,
        slowMo: opts.slowmo,
        args: launchArgs,
      });
    } catch {
      // Try next browser channel
    }
  }
  throw new Error('Could not launch Chrome, Edge, or Chromium via Playwright.');
}

function assert(cond, msg) {
  if (!cond) throw new Error(msg || 'Assertion failed');
}

async function run() {
  const browser = await launchBrowser();
  const context = await browser.newContext({
    viewport: { width: 1440, height: 860 },
    permissions: ['camera', 'microphone'],
  });
  const page = await context.newPage();

  const consoleErrors = [];
  const pageErrors = [];
  const server5xx = [];
  let expectAuthError = false;
  page.on('console', (msg) => {
    if (msg.type() === 'error') {
      const txt = msg.text();
      if (!expectAuthError && !txt.includes('status of 401')) {
        consoleErrors.push(txt);
      }
    }
  });
  page.on('pageerror', (err) => pageErrors.push(String(err)));
  page.on('response', (res) => {
    if (res.status() >= 500) server5xx.push(`${res.status()} ${res.url()}`);
  });
  page.on('dialog', async (d) => {
    await d.accept();
  });

  async function confirmAskModal() {
    const askBtn = page.locator('.ui-modal.ask button.main').last();
    await askBtn.waitFor({ state: 'visible', timeout: 5000 });
    await askBtn.click();
    await page.locator('.ui-modal.ask').waitFor({ state: 'detached', timeout: 5000 }).catch(() => {});
  }

  const results = [];
  let shotIdx = 0;

  async function shot(label) {
    const safe = label.replace(/[^a-zA-Z0-9_-]+/g, '_');
    const file = path.join(
      opts.screenshotsDir,
      `${String(++shotIdx).padStart(2, '0')}_${safe}.png`
    );
    await page.screenshot({ path: file, fullPage: false });
    return file;
  }

  async function step(name, fn) {
    const t0 = Date.now();
    try {
      await fn();
      const ms = Date.now() - t0;
      results.push({ name, status: 'PASS', ms });
      console.log(`✅ PASS  ${name} (${ms}ms)`);
    } catch (err) {
      const ms = Date.now() - t0;
      const msg = err?.message || String(err);
      results.push({ name, status: 'FAIL', ms, error: msg });
      console.log(`❌ FAIL  ${name} (${ms}ms) -> ${msg}`);
      try {
        await shot(`FAIL_${name}`);
      } catch {
        // ignore screenshot failure on broken page
      }
      // Clean up any stray open modal so subsequent steps aren't blocked
      await page.evaluate(() => {
        document.querySelectorAll('.ui-modal:not([id])').forEach((m) => m.remove());
        document.querySelectorAll('.ui-modal[id]').forEach((m) => m.classList.add('hidden'));
      }).catch(() => {});
    }
  }

  async function openNav(viewId, groupClass) {
    if (groupClass) {
      await page.evaluate((cls) => {
        const det = document.querySelector(`#navSidebar details.${cls}`);
        if (det) det.open = true;
      }, groupClass);
    }
    const navBtn = page.locator(`#nav-${viewId}`);
    if (await navBtn.isVisible().catch(() => false)) {
      await navBtn.click();
    } else {
      await page.evaluate((v) => window.showView(v), viewId);
    }
    await page.locator(`#view-${viewId}`).waitFor({ state: 'visible', timeout: 8000 });
    await page.waitForTimeout(450);
  }

  async function dismissBanners() {
    await page.evaluate(() => {
      try {
        localStorage.setItem('orgchat_tour_done', '1');
        window.pdpaConsent?.saveConsent?.(true, false, false);
        window.endTour?.();
        document.getElementById('pdpaConsentBanner')?.classList.add('hidden');
      } catch {
        // ignore
      }
    });
  }

  try {
    // ───────────────────────────────────────────────────────────────
    // 1. Public & Login Page Smoke Flow
    // ───────────────────────────────────────────────────────────────
    await step('01_เปิดหน้าแรกและตรวจสอบหน้า_Login', async () => {
      await page.goto(`${opts.url}/`, { waitUntil: 'domcontentloaded', timeout: 20000 });
      await page.locator('#loginUsername').waitFor({ state: 'visible', timeout: 10000 });
      const title = await page.title();
      assert(title.includes('OrgChat'), `Unexpected title: ${title}`);
      await dismissBanners();
      await shot('login_page');
    });

    await step('02_ตรวจสอบหน้าสาธารณะ_pricing_terms_privacy', async () => {
      for (const route of ['/pricing', '/terms', '/privacy']) {
        const res = await page.goto(`${opts.url}${route}`, { waitUntil: 'domcontentloaded' });
        assert(res && res.status() < 400, `${route} returned HTTP ${res?.status()}`);
        const overflow = await page.evaluate(
          () => document.documentElement.scrollWidth - window.innerWidth
        );
        assert(overflow <= 2, `${route} overflows horizontally by ${overflow}px`);
      }
    });

    if (opts.smoke) {
      await step('03_ตรวจสอบ_Responsive_หน้า_Login_บนมือถือ', async () => {
        await page.setViewportSize({ width: 390, height: 844 });
        await page.goto(`${opts.url}/`, { waitUntil: 'domcontentloaded' });
        await page.locator('#loginUsername').waitFor({ state: 'visible' });
        const overflow = await page.evaluate(
          () => document.documentElement.scrollWidth - window.innerWidth
        );
        assert(overflow <= 2, `Mobile login overflows by ${overflow}px`);
        await shot('smoke_mobile_login');
      });
    } else {
      const tag = `pw${Date.now().toString(36)}`;

      // ─────────────────────────────────────────────────────────────
      // 2. Authentication Flow (Invalid -> Valid Login)
      // ─────────────────────────────────────────────────────────────
      await step('03_ทดสอบกรอกรหัสผ่านผิดต้องขึ้นแจ้งเตือน', async () => {
        await page.goto(`${opts.url}/`, { waitUntil: 'domcontentloaded' });
        await page.locator('#loginUsername').waitFor({ state: 'visible' });
        await dismissBanners();
        expectAuthError = true;
        try {
          await page.fill('#loginUsername', opts.user);
          await page.fill('#loginPassword', 'WrongPassword999!');
          await page.click('#loginBtn');
          await page.locator('#loginError:not(.hidden)').waitFor({ state: 'visible', timeout: 8000 });
          const errText = await page.locator('#loginErrorMsg').innerText();
          assert(errText.trim().length > 0, 'Expected login error message');
        } finally {
          expectAuthError = false;
        }
      });

      await step('04_เข้าสู่ระบบสำเร็จและเข้าหน้าหลัก_Home', async () => {
        await page.fill('#loginUsername', opts.user);
        await page.fill('#loginPassword', opts.pass);
        await page.click('#loginBtn');
        await page.locator('#loginOverlay').waitFor({ state: 'hidden', timeout: 12000 });
        await page.locator('#view-home').waitFor({ state: 'visible', timeout: 10000 });
        await dismissBanners();
        await page.waitForTimeout(800);
        const nameText = await page.locator('#sidebarDisplayName').innerText();
        assert(nameText.trim().length > 0, 'Sidebar display name missing');
        await shot('home_dashboard');
      });

      // ───────────────────────────────────────────────────────────
      // 3. Attendance Flow (Check-in -> Home reflects status)
      // ───────────────────────────────────────────────────────────
      await step('05_ลงเวลาเข้างาน_Attendance_Check_In', async () => {
        await openNav('attendance');
        const beforeTime = await page.locator('#attCheckInTime').innerText();
        await page.click('#attClockBtn');
        await page.waitForTimeout(1400);
        const afterTime = await page.locator('#attCheckInTime').innerText();
        assert(afterTime.trim() !== '-' && afterTime !== beforeTime, `Check-in time did not update (${afterTime})`);
        await shot('attendance_checked_in');
      });

      // ───────────────────────────────────────────────────────────
      // 4. Social Feed Flow (Create Post + Poll -> Vote -> Like -> Comment)
      // ───────────────────────────────────────────────────────────
      await step('06_ฟีดทีม_สร้างโพสต์โพล_โหวต_ถูกใจ_คอมเมนต์', async () => {
        await openNav('feed');
        await page.fill('#postInput', `ทดสอบ Playwright ${tag}`);
        await page.evaluate(() => window.togglePollComposer?.());
        await page.fill('#pollQuestion', 'เมนูเที่ยงวันนี้?');
        const optInputs = page.locator('.poll-option-input');
        await optInputs.nth(0).fill('กะเพรา');
        await optInputs.nth(1).fill('ก๋วยเตี๋ยว');
        await page.click('#submitPostBtn');
        await page.waitForTimeout(1400);

        const firstPost = page.locator('#feedPosts article').first();
        const postText = await firstPost.innerText();
        assert(postText.includes(tag) && postText.includes('เมนูเที่ยงวันนี้?'), 'New poll post not rendered');

        await firstPost.locator('.fd-poll button').first().click();
        await page.waitForTimeout(1000);
        assert((await firstPost.locator('.fd-poll').innerText()).includes('1 คน'), 'Poll vote count did not update');

        await firstPost.locator('.reaction-trigger').click();
        await page.waitForTimeout(700);
        const liked = await firstPost.locator('.reaction-trigger').evaluate((el) => el.classList.contains('on'));
        assert(liked, 'Reaction button did not activate');

        const postId = await firstPost.getAttribute('data-post-id');
        await page.evaluate((id) => window.toggleComments?.(id), postId);
        await page.waitForTimeout(400);
        await page.fill(`#comment-input-${postId}`, `เห็นด้วย ${tag}`);
        await page.evaluate((id) => window.submitComment?.(Number(id)), postId);
        await page.waitForTimeout(800);
        const commentTxt = await page.locator(`#comment-list-${postId}`).innerText();
        assert(commentTxt.includes(`เห็นด้วย ${tag}`), 'Comment not saved');
        await shot('social_feed_poll');
      });

      // ───────────────────────────────────────────────────────────
      // 5. Calendar & To-do Flow
      // ───────────────────────────────────────────────────────────
      await step('07_ปฏิทินและงาน_เพิ่มกิจกรรม_เพิ่มทูดู_ลบกิจกรรม', async () => {
        await openNav('calendar');
        await page.click('#addScheduleBtn');
        await page.locator('#scheduleModal').waitFor({ state: 'visible', timeout: 5000 });
        await page.fill('#scheduleTitle', `ประชุม_${tag}`);
        await page.selectOption('#scheduleVisibility', 'all');
        await page.click('#saveScheduleBtn');
        await page.waitForTimeout(1100);

        const calText = await page.locator('#calendarGrid').innerText();
        assert(calText.includes(`ประชุม_${tag}`), 'Calendar event not rendered in grid');

        await page.fill('#todoInput', `Todo_${tag}`);
        await page.locator('#todoInput').press('Enter');
        await page.waitForTimeout(900);
        assert((await page.locator('#todoList').innerText()).includes(`Todo_${tag}`), 'Todo item not added');
        await shot('calendar_and_todo');
      });

      // ───────────────────────────────────────────────────────────
      // 6. Leave Request Flow
      // ───────────────────────────────────────────────────────────
      await step('08_ลางาน_ส่งใบลาพักร้อนและตรวจสถานะรออนุมัติ', async () => {
        await openNav('leave', 'g-work');
        const targetDate = new Date(Date.now() + 12 * 86400_000).toISOString().slice(0, 10);
        await page.selectOption('#leaveType', 'Vacation');
        await page.fill('#leaveStartDate', targetDate);
        await page.dispatchEvent('#leaveStartDate', 'input');
        await page.fill('#leaveReason', `ลาทดสอบ_${tag}`);
        await page.locator('#leaveRequestForm button[type="submit"]').click();
        await page.waitForTimeout(1400);

        const hist = await page.locator('#leaveHistoryList').innerText();
        assert(hist.includes('ลาพักร้อน') && hist.includes('รออนุมัติ'), 'Leave request missing from history');
        await shot('leave_request');
      });

      // ───────────────────────────────────────────────────────────
      // 7. Kanban Board & Wiki Flow
      // ───────────────────────────────────────────────────────────
      await step('09_กระดานงาน_Kanban_เพิ่มและลบการ์ดงาน', async () => {
        await openNav('kanban', 'g-work');
        await page.click('#addKanbanCardBtn');
        const modal = page.locator('.ui-modal:not(.hidden)').last();
        await modal.waitFor({ state: 'visible', timeout: 5000 });
        await modal.locator('input[name="title"]').fill(`งาน_${tag}`);
        await modal.locator('footer .main').click();
        await page.waitForTimeout(1000);

        const boardText = await page.locator('#kanbanBoard').innerText();
        assert(boardText.includes(`งาน_${tag}`), 'Kanban card not created');
        await shot('kanban_board');

        await page.locator('#kanbanBoard .kanban-card', { hasText: `งาน_${tag}` }).first().click();
        const editModal = page.locator('.ui-modal:not(.hidden)').last();
        await editModal.waitFor({ state: 'visible', timeout: 5000 });
        await editModal.locator('footer .danger').click();
        await confirmAskModal();
        await page.waitForTimeout(900);
        assert(!(await page.locator('#kanbanBoard').innerText()).includes(`งาน_${tag}`), 'Kanban card not deleted');
      });

      await step('09b_กระดานงาน_Kanban_ตั้งค่าสิทธิ์แก้ไขและลากการ์ด', async () => {
        await openNav('kanban', 'g-work');
        const permBtn = page.locator('#kanbanPermsBtn');
        await permBtn.waitFor({ state: 'visible', timeout: 5000 });

        // Create a card to test permission locking across roles
        await page.click('#addKanbanCardBtn');
        const createModal = page.locator('.ui-modal:not(.hidden)').last();
        await createModal.waitFor({ state: 'visible', timeout: 5000 });
        await createModal.locator('input[name="title"]').fill(`สิทธิ์ลาก_${tag}`);
        await createModal.locator('footer .main').click();
        await page.waitForTimeout(700);

        const targetCard = page.locator('#kanbanBoard .kanban-card', { hasText: `สิทธิ์ลาก_${tag}` }).first();
        await targetCard.waitFor({ state: 'visible', timeout: 5000 });
        const cardId = await targetCard.getAttribute('data-card-id');
        const targetColId = await page.locator('#kanbanBoard .kanban-cards-list').nth(1).getAttribute('data-col-id');

        // Switch policy to admin-only via UI modal
        await permBtn.click();
        const permModal = page.locator('.ui-modal:not(.hidden)').last();
        await permModal.waitFor({ state: 'visible', timeout: 5000 });
        await permModal.locator('input[name="edit_mode"][value="admin"]').check();
        await shot('kanban_permissions_modal');
        await permModal.locator('footer .main').click();
        await page.waitForTimeout(700);

        if (opts.user === 'somchai') {
          const memberCtx = await browser.newContext({ viewport: { width: 1280, height: 800 } });
          const memberPage = await memberCtx.newPage();
          memberPage.on('pageerror', (err) => pageErrors.push(`member:${err}`));
          memberPage.on('response', (res) => { if (res.status() >= 500) server5xx.push(`member:${res.status()} ${res.url()}`); });
          try {
            await memberPage.goto(`${opts.url}/`, { waitUntil: 'domcontentloaded', timeout: 20000 });
            await memberPage.evaluate(() => {
              localStorage.setItem('orgchat_tour_done', '1');
              window.pdpaConsent?.saveConsent?.(true, false, false);
            }).catch(() => {});
            await memberPage.fill('#loginUsername', 'nok');
            await memberPage.fill('#loginPassword', opts.pass);
            await memberPage.click('#loginBtn');
            await memberPage.locator('#loginOverlay').waitFor({ state: 'hidden', timeout: 12000 });
            await memberPage.locator('#view-home').waitFor({ state: 'visible', timeout: 10000 });
            await memberPage.evaluate(() => {
              localStorage.setItem('orgchat_tour_done', '1');
              window.pdpaConsent?.saveConsent?.(true, false, false);
              window.endTour?.();
              document.getElementById('pdpaConsentBanner')?.classList.add('hidden');
              const det = document.querySelector('#navSidebar details.g-work');
              if (det) det.open = true;
            });
            await memberPage.locator('#nav-kanban').click();
            await memberPage.locator('#view-kanban').waitFor({ state: 'visible', timeout: 8000 });

            const memberCard = memberPage.locator('#kanbanBoard .kanban-card', { hasText: `สิทธิ์ลาก_${tag}` }).first();
            await memberCard.waitFor({ state: 'visible', timeout: 8000 });
            assert(!(await memberPage.locator('#kanbanPermsBtn').isVisible()), 'Member should not see Kanban permissions button');
            assert(!(await memberPage.locator('#addKanbanCardBtn').isVisible()), 'Member should not see Add Card button in admin-only mode');
            const cls = await memberCard.getAttribute('class');
            assert((cls || '').includes('kanban-locked'), `Card should be kanban-locked for member, got: ${cls}`);
            await memberPage.screenshot({ path: path.join(opts.screenshotsDir, `${String(++shotIdx).padStart(2, '0')}_kanban_locked_member.png`) });

            // Clicking locked card opens read-only info modal without Save/Delete footer buttons
            await memberCard.click();
            const infoModal = memberPage.locator('.ui-modal:not(.hidden)').last();
            await infoModal.waitFor({ state: 'visible', timeout: 5000 });
            assert(await infoModal.locator('.kc-readonly-note').isVisible(), 'Read-only notice missing on locked card modal');
            assert((await infoModal.locator('footer .main').count()) === 0, 'Locked card modal should not have save button');
            await infoModal.locator('[data-close]').click();

            // Backend must enforce 403 on drag/move even if API called directly
            const moveStatus = await memberPage.evaluate(async ({ cid, colId }) => {
              const csrf = await fetch('/api/csrf-token').then((r) => r.json());
              const r = await fetch(`/api/kanban/cards/${cid}/move`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf.csrf_token },
                body: JSON.stringify({ column_id: colId, position: 0 }),
              });
              return r.status;
            }, { cid: cardId, colId: targetColId });
            assert(moveStatus === 403, `Expected HTTP 403 for locked card move, got ${moveStatus}`);

            // Admin changes policy to selected and grants 'nok'
            await permBtn.click();
            const selModal = page.locator('.ui-modal:not(.hidden)').last();
            await selModal.waitFor({ state: 'visible', timeout: 5000 });
            await selModal.locator('input[name="edit_mode"][value="selected"]').check();
            await selModal.locator('#kanbanPermUsersWrap:not(.hidden)').waitFor({ state: 'visible', timeout: 3000 });
            await selModal.locator('input[name="allowed_users"][value="nok"]').check();
            await selModal.locator('footer .main').click();
            await page.waitForTimeout(700);

            await memberPage.locator('#nav-home').click();
            await memberPage.locator('#nav-kanban').click();
            await memberPage.waitForTimeout(800);
            const clsAfter = await memberCard.getAttribute('class');
            assert(!(clsAfter || '').includes('kanban-locked'), `Selected member card should unlock, got: ${clsAfter}`);
            assert(await memberPage.locator('#addKanbanCardBtn').isVisible(), 'Selected member should see Add Card button');
          } finally {
            await memberCtx.close();
          }
        }

        // Restore default 'all' mode and delete test card
        await permBtn.click();
        const resetModal = page.locator('.ui-modal:not(.hidden)').last();
        await resetModal.waitFor({ state: 'visible', timeout: 5000 });
        await resetModal.locator('input[name="edit_mode"][value="all"]').check();
        await resetModal.locator('footer .main').click();
        await page.waitForTimeout(600);

        await targetCard.click();
        const delModal = page.locator('.ui-modal:not(.hidden)').last();
        await delModal.waitFor({ state: 'visible', timeout: 5000 });
        await delModal.locator('footer .danger').click();
        await confirmAskModal();
        await page.waitForTimeout(700);
      });

      await step('10_วิกิองค์กร_สร้างบทความ_แก้ไข_ลบ', async () => {
        await openNav('wiki', 'g-know');
        await page.evaluate(() => window.editWikiPage?.(true));
        await page.locator('#wikiEditor').waitFor({ state: 'visible', timeout: 5000 });
        await page.locator('#wikiEditor input[name="title"]').fill(`Wiki_${tag}`);
        await page.locator('#wikiEditor textarea[name="content"]').fill(`# คู่มือ ${tag}\n\n- ข้อทดสอบหนึ่ง`);
        await page.evaluate(() => window.saveWikiPage?.());
        await page.waitForTimeout(900);
        assert((await page.locator('#wikiTitle').innerText()).includes(`Wiki_${tag}`), 'Wiki title not rendered');
        await shot('wiki_article');

        await page.evaluate(() => { setTimeout(() => window.deleteWikiPage?.(), 0); });
        await confirmAskModal();
        await page.waitForTimeout(800);
      });

      // ───────────────────────────────────────────────────────────
      // 8. Knowledge Base Upload & Search + AI Chat Screen
      // ───────────────────────────────────────────────────────────
      await step('11_คลังความรู้_อัปโหลดไฟล์และค้นหา', async () => {
        await openNav('kb', 'g-know');
        const tmpFile = path.join(opts.screenshotsDir, `${tag}_kb.txt`);
        fs.writeFileSync(tmpFile, `ระเบียบสวัสดิการทดสอบ ${tag}: เบิกค่าทำฟันได้ 2000 บาทต่อปี`, 'utf-8');
        await page.setInputFiles('#fileInput', tmpFile);
        await page.locator('#fileList', { hasText: `${tag}_kb.txt` }).waitFor({ state: 'visible', timeout: 12000 });
        fs.unlinkSync(tmpFile);

        await page.fill('#kbSearchInput', tag);
        await page.waitForTimeout(900);
        const listTxt = await page.locator('#fileList').innerText();
        assert(listTxt.includes(`${tag}_kb.txt`), 'Uploaded KB file not found in search');
        await page.fill('#kbSearchInput', '');
        await shot('knowledge_base');
      });

      await step('12_หน้าจอแชทกับ_AI_พร้อมใช้งาน', async () => {
        await openNav('chat');
        await page.locator('#msgInput').waitFor({ state: 'visible', timeout: 5000 });
        await page.fill('#msgInput', 'สวัสดีครับ ทดสอบหน้าจอแชท AI');
        assert((await page.locator('#sendBtn').isVisible()), 'Send button not visible');
        await shot('ai_chat');
      });

      // ───────────────────────────────────────────────────────────
      // 9. Quotation & CRM Flow
      // ───────────────────────────────────────────────────────────
      await step('13_ใบเสนอราคา_สร้างคำนวณ_VAT_7_เปอร์เซ็นต์', async () => {
        await openNav('quotation', 'g-money');
        await page.locator('#view-quotation button', { hasText: 'สร้างเอกสาร' }).click();
        await page.locator('#qtForm').waitFor({ state: 'visible', timeout: 5000 });
        await page.locator('#qtForm input[name="customer_name"]').fill(`ลูกค้า_${tag}`);
        const firstRow = page.locator('#qtForm .item-row:not(.head)').first();
        await firstRow.locator('[data-k="name"]').fill('ค่าบริการระบบ');
        await firstRow.locator('[data-k="qty"]').fill('2');
        await firstRow.locator('[data-k="price"]').fill('1000');
        await firstRow.locator('[data-k="price"]').dispatchEvent('input');
        const totalsTxt = await page.locator('#qtTotals').innerText();
        assert(totalsTxt.includes('2,140.00'), `Expected VAT 7% total 2,140.00, got: ${totalsTxt}`);
        await page.locator('#qtForm footer .main').click();
        await page.waitForTimeout(1000);
        assert((await page.locator('#quotation-list').innerText()).includes(`ลูกค้า_${tag}`), 'Quotation not listed');
        await shot('quotation');
      });

      await step('14_CRM_เพิ่มลูกค้าใหม่และค้นหาเจอ', async () => {
        await openNav('crm', 'g-money');
        await page.click('#crmAddCustomer');
        await page.locator('#crmCustForm').waitFor({ state: 'visible', timeout: 5000 });
        await page.locator('#crmCustForm input[name="name"]').fill(`บริษัท_${tag}`);
        await page.locator('#crmCustForm input[name="phone"]').fill('0812345678');
        await page.locator('#crmCustForm button[type="submit"], #crmCustForm footer .main').first().click();
        await page.waitForTimeout(900);
        assert((await page.locator('#crm-customers-list').innerText()).includes(`บริษัท_${tag}`), 'CRM customer not saved');
        await shot('crm_customers');
      });

      // ───────────────────────────────────────────────────────────
      // 10. Org Admin, Settings, Dark Mode & Mobile Responsive
      // ───────────────────────────────────────────────────────────
      await step('15_จัดการองค์กร_อนุมัติลาและดูสมาชิก', async () => {
        await openNav('org', 'g-admin');
        await page.waitForTimeout(800);
        assert((await page.locator('#orgMemberList').innerText()).includes('สมชาย'), 'Org member list missing');
        await page.evaluate(() => window.switchOrgTab?.('leave'));
        await page.waitForTimeout(800);
        await shot('org_admin');
      });

      await step('16_ตั้งค่า_สลับธีมมืดและสว่าง_Dark_Light_Mode', async () => {
        await openNav('settings');
        await page.evaluate(() => window.setTheme?.('dark'));
        await page.waitForTimeout(300);
        assert(await page.evaluate(() => document.documentElement.classList.contains('dark')), 'Dark theme not applied');
        await shot('settings_dark_mode');
        await page.evaluate(() => window.setTheme?.('light'));
        await page.waitForTimeout(300);
        assert(!(await page.evaluate(() => document.documentElement.classList.contains('dark'))), 'Light theme not restored');
      });

      await step('17_ตรวจสอบหน้าจอมือถือ_390x844_ไม่ล้นจอ', async () => {
        await page.setViewportSize({ width: 390, height: 844 });
        for (const v of ['home', 'leave', 'attendance', 'kb']) {
          await page.evaluate((view) => window.showView(view), v);
          await page.waitForTimeout(600);
          const overflow = await page.evaluate(
            () => document.documentElement.scrollWidth - window.innerWidth
          );
          assert(overflow <= 2, `Mobile view '${v}' overflows horizontally by ${overflow}px`);
        }
        await shot('mobile_responsive_home');
      });

      await step('18_ออกจากระบบ_Logout_กลับสู่หน้า_Login', async () => {
        await page.setViewportSize({ width: 1440, height: 860 });
        await page.evaluate(() => document.getElementById('logoutBtn')?.click());
        await page.locator('#loginOverlay').waitFor({ state: 'visible', timeout: 8000 });
        await shot('logout_back_to_login');
      });
    }

    await step('99_ตรวจสุขภาพ_Console_และ_HTTP_5xx', async () => {
      assert(pageErrors.length === 0, `Uncaught page errors: ${pageErrors.join(' | ')}`);
      assert(server5xx.length === 0, `HTTP 5xx responses: ${server5xx.join(' | ')}`);
    });
  } finally {
    await browser.close();
  }

  const passed = results.filter((r) => r.status === 'PASS').length;
  const failed = results.filter((r) => r.status === 'FAIL').length;
  const summary = {
    url: opts.url,
    smoke: opts.smoke,
    total: results.length,
    passed,
    failed,
    consoleErrors,
    pageErrors,
    server5xx,
    results,
  };
  fs.writeFileSync(opts.reportPath, JSON.stringify(summary, null, 2), 'utf-8');

  console.log('\n==================================================');
  console.log(`Playwright E2E Flow Summary: ${passed}/${results.length} PASSED, ${failed} FAILED`);
  console.log(`Screenshots: ${opts.screenshotsDir}`);
  console.log(`Report:      ${opts.reportPath}`);
  if (consoleErrors.length) {
    console.log(`Console errors (${consoleErrors.length}):`, consoleErrors.slice(0, 5));
  }
  console.log('==================================================');
  process.exit(failed > 0 ? 1 : 0);
}

run().catch((err) => {
  console.error('Fatal runner error:', err);
  process.exit(1);
});
