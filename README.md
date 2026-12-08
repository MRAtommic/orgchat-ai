# 🏢 OrgChat — AI ผู้ช่วยองค์กร

ระบบ AI Chatbot สำหรับจัดการความรู้ในองค์กร (RAG Engine) ที่ช่วยให้คุณสามารถอัปโหลดเอกสาร (PDF, CSV, TXT, รูปภาพ) และสอบถามข้อมูลจากเอกสารเหล่านั้นได้ทันทีผ่าน Google Gemini AI

## ✨ คุณสมบัติ
- **RAG System**: ค้นหาข้อมูลที่เกี่ยวข้องจากเอกสารของคุณโดยเฉพาะ
- **Multi-format Support**: รองรับไฟล์ PDF, CSV, แผ่นงาน, ข้อความ และรูปภาพ (OCR)
- **Modern UI**: หน้าตาสวยงาม ใช้งานง่าย รองรับ Dark Mode และ Responsive
- **Secure**: เก็บข้อมูลและ API Key ไว้บนเครื่องของคุณเท่านั้น

## 🛠 การติดตั้ง

### 1. ติดตั้ง Dependencies
ใช้ Python 3.10 ขึ้นไป และรันคำสั่ง:
```bash
pip install -r requirements.txt
```

### 2. ติดตั้ง Tesseract-OCR (สำหรับอ่านรูปภาพ)
- **Windows**: ดาวน์โหลดตัวติดตั้งจาก [GitHub tesseract-ocr](https://github.com/UB-Mannheim/tesseract/wiki) และเพิ่ม Path ไปยัง System Environment
- **Linux**: `sudo apt install tesseract-ocr tesseract-ocr-tha`

### 3. ตั้งค่า API Key
- ไปที่ [Google AI Studio](https://aistudio.google.com) เพื่อรับ API Key
- สามารถใส่ผ่านหน้าเว็บได้โดยตรง หรือสร้างไฟล์ `.env` และใส่:
```env
GEMINI_API_KEY=your_api_key_here
```

## 🚀 วิธีใช้งาน
ดับเบิลคลิก `Run_OrgChat.bat` (Windows) ไฟล์นี้จะติดตั้งทุกอย่างให้แล้วเปิดเซิร์ฟเวอร์ หรือรันเอง:
```bash
cd webai
python app_server.py
```
จากนั้นเปิดเบราว์เซอร์ไปที่ `http://localhost:5005`

## 📂 โครงสร้างโปรเจกต์
```
orgchat-ai/
├── webai/                 ตัวแอป (Flask)
│   ├── app_server.py      จุดเริ่มเซิร์ฟเวอร์
│   ├── routes/            API แยกตามหมวด
│   ├── db/                ฐานข้อมูล
│   ├── templates/         หน้า HTML
│   ├── static/            CSS, JavaScript, ฟอนต์, รูป
│   ├── tests/             ชุดทดสอบ
│   ├── tools/             สคริปต์ดูแลระบบ
│   └── deploy/            ตั้งค่าเซิร์ฟเวอร์จริง (VPS, Raspberry Pi, Docker)
├── docs/
│   ├── guides/            คู่มือติดตั้ง ตั้งค่า .env, Google OAuth, ส่งมอบระบบ
│   ├── plans/             แผนงานแก้บั๊กและฟีเจอร์
│   ├── reports/           รายงานผลตรวจคุณภาพ
│   ├── design/            แนวทางออกแบบเดิม
│   └── thesis/            รูปเล่มโปรเจกต์จบ (LaTeX), โปสเตอร์, ภาพหน้าจอ
├── samples/
│   ├── company-docs/      เอกสารบริษัทตัวอย่าง สำหรับทดสอบคลังความรู้
│   └── finance-docs/      สลิป ใบเสร็จ statement สำหรับทดสอบระบบรายจ่าย
├── Run_OrgChat.bat        ติดตั้งและเปิดแอปในคลิกเดียว
└── Dockerfile, Procfile, railway.toml   สำหรับ deploy
```
