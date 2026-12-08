# OrgChat AI — Playwright E2E Flow Suite

ชุดสคริปต์ทดสอบ **End-to-End Flow การทำงานจริงบนเบราว์เซอร์ด้วย Playwright** ครอบคลุมตั้งแต่ Login จนถึงทุกฟีเจอร์หลักของระบบ (Desktop + Mobile + Light/Dark Mode)

---

## ครอบคลุม Flow การทำงานอะไรบ้าง (`e2e_flow.mjs`)

1. **Public & Auth Flow**: หน้า Login, หน้าสาธารณะ (`/pricing`, `/terms`, `/privacy`), กรอกรหัสผิดต้องขึ้นเตือน, Login สำเร็จเข้า Dashboard
2. **Home Dashboard**: ตรวจสอบหน้าหลัก, ชื่อผู้ใช้, สถานะต่าง ๆ
3. **Attendance Flow**: ลงเวลาเข้างาน (Check-in) และตรวจเวลาอัปเดตจริงบนหน้าจอ
4. **Social Feed Flow**: โพสต์ข้อความพร้อมโพล, โหวต, กดถูกใจ (Reaction), คอมเมนต์
5. **Calendar & To-do Flow**: เปิด Modal เพิ่มกิจกรรม, เลือกการมองเห็น, บันทึกลงตารางปฏิทิน, เพิ่มรายการ To-do
6. **Leave Request Flow**: ส่งคำขอลางานและตรวจสถานะ `รออนุมัติ` ในประวัติการลา
7. **Kanban & Wiki Flow**: เพิ่มการ์ดงานในบอร์ด -> ลบ, เขียนบทความ Wiki -> บันทึก -> ลบ
8. **Knowledge Base & AI Chat Flow**: อัปโหลดไฟล์ `.txt` เข้าคลังความรู้, ค้นหาไฟล์, เปิดหน้าจอแชทกับ AI
9. **Quotation & CRM Flow**: สร้างใบเสนอราคาพร้อมตรวจการคำนวณ VAT 7% (`2,140.00`), เพิ่มลูกค้าใน CRM
10. **Org Admin, Settings, Theme & Responsive**: เปิดจัดการองค์กร/อนุมัติลา, สลับ Light/Dark Mode, ตรวจขนาดหน้าจอมือถือ `390x844` ไม่ล้นจอ, Logout กลับหน้า Login, และตรวจสอบว่าไม่มี JavaScript Page Error หรือ HTTP 5xx

---

## วิธีรันใช้งาน

### 1) รันแบบจำลอง (Isolated Mode — แนะนำ ปลอดภัยต่อข้อมูลจริง 100%)
ระบบจะสร้างฐานข้อมูลจำลองชั่วคราว (`somchai / Passw0rd!123`) รัน Playwright จบแล้วลบทิ้งให้อัตโนมัติ:
```powershell
cd "C:\Users\FEWIT\Desktop\website project me\orgchat-ai-main\playwright_flows"
..\webai\.venv\Scripts\python.exe run_playwright_flow.py
```

### 2) รันแบบเปิดหน้าต่าง Chrome ให้เห็นคลิกจริงทีละขั้น (`--headed`)
```powershell
..\webai\.venv\Scripts\python.exe run_playwright_flow.py --headed --slowmo 250
```

### 3) รันตรวจหน้าเว็บจริงแบบอ่านอย่างเดียว (`--smoke`)
```powershell
..\webai\.venv\Scripts\python.exe run_playwright_flow.py --smoke --url https://openchat.sbs
```

ผลลัพธ์และภาพหน้าจอทุกขั้นตอนจะบันทึกไว้ใน:
- `playwright_flows/screenshots/`
- `playwright_flows/last_report.json`
