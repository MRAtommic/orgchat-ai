// แปลรหัสกิจกรรมในบันทึกเป็นภาษาไทย
const AUDIT_ACTIONS = {
  USER_LOGIN: 'เข้าสู่ระบบ', USER_LOGIN_2FA: 'เข้าสู่ระบบ (2FA)', USER_LOGIN_GOOGLE: 'เข้าสู่ระบบด้วย Google',
  USER_LOGIN_LINE: 'เข้าสู่ระบบด้วย LINE', USER_LOGIN_QR: 'เข้าสู่ระบบด้วย QR',
  LOGIN_SUCCESS: 'เข้าสู่ระบบ', LOGIN_FAILED: 'เข้าสู่ระบบผิดพลาด', LOGIN_2FA_FAILED: 'ยืนยัน 2FA ไม่ผ่าน',
  ACCOUNT_LOCKOUT: 'บัญชีถูกล็อกชั่วคราว', USER_LOGOUT: 'ออกจากระบบ',
  '2FA_ENABLED': 'เปิดยืนยัน 2 ชั้น (2FA)', '2FA_DISABLED': 'ปิดยืนยัน 2 ชั้น (2FA)',
  PASSWORD_RESET: 'รีเซ็ตรหัสผ่าน', ORG_SWITCH: 'สลับองค์กร',
  SUPERADMIN_AUDIT_EXPORTED: 'ส่งออกบันทึกทั้งระบบ (Super Admin)',
  CHAT_QUERY: 'ถาม AI', AI_CHAT: 'ถาม AI', AI_RAG_QUERY: 'ถาม AI จากเอกสาร', FILE_UPLOAD: 'อัปโหลดไฟล์เข้าคลังความรู้', FILE_DELETE: 'ลบไฟล์',
  UPDATE_CLEARANCE: 'ปรับระดับสิทธิ์เอกสาร', CATEGORY_DEPT_ACCESS: 'กำหนดแผนกที่ใช้เอกสารได้', APPROVAL_DECIDED: 'พิจารณาคำขอเบิกเงิน',
  LINE_RICHMENU_SETUP: 'สร้างเมนู LINE', ORG_SECURITY_POLICY_UPDATED: 'แก้นโยบายความปลอดภัย', ORG_AUDIT_EXPORTED: 'ดาวน์โหลดบันทึกกิจกรรม',
  ORG_INVITE_REVOKED: 'ยกเลิกลิงก์เชิญ', ORG_MEMBERS_IMPORTED: 'นำเข้าสมาชิก', ORG_MEMBER_OFFBOARDED: 'ดำเนินการพนักงานลาออก', ORG_MEMBER_JOINED_VIA_TOKEN: 'เข้าร่วมผ่านลิงก์เชิญ',
  SECURITY_IP_UNBLOCKED: 'เลิกบล็อก IP', SECURITY_ALERT_PROMPT_INJECTION: 'มีคนพยายามหลอก AI', WAF_ATTACK_BLOCKED: 'บล็อกการโจมตี',
};
// บันทึกส่วนใหญ่เป็นประโยคอังกฤษ จึงแปลตามรูปแบบ
const AUDIT_PATTERNS = [
  [/^logged in|^login successful|^simulated line login/i, 'เข้าสู่ระบบ'],
  [/^new post/i, 'สร้างโพสต์'], [/^post deleted/i, 'ลบโพสต์'],
  [/^(uploaded|added) file/i, 'เพิ่มไฟล์'], [/^renamed file/i, 'เปลี่ยนชื่อไฟล์'], [/^deleted file/i, 'ลบไฟล์'], [/^assigned file/i, 'ย้ายหมวดไฟล์'], [/^reprocessed file/i, 'อ่านไฟล์ใหม่'],
  [/^added kb category/i, 'เพิ่มหมวดในคลังความรู้'], [/^updated kb category/i, 'แก้หมวดในคลังความรู้'], [/^deleted kb category/i, 'ลบหมวดในคลังความรู้'],
  [/^created department/i, 'เพิ่มแผนก'], [/^updated department/i, 'แก้แผนก'], [/^deleted department/i, 'ลบแผนก'],
  [/^created org announcement/i, 'ประกาศ'], [/^deleted org announcement/i, 'ลบประกาศ'],
  [/^(created|added).*schedule/i, 'เพิ่มนัดหมาย'], [/^updated schedule/i, 'แก้นัดหมาย'], [/^deleted schedule/i, 'ลบนัดหมาย'],
  [/^permissions updated/i, 'ปรับสิทธิ์ผู้ใช้'], [/^profile updated/i, 'แก้โปรไฟล์'], [/^updated business profile/i, 'แก้ข้อมูลบริษัท'],
  [/reset password|^password changed/i, 'เปลี่ยนรหัสผ่าน'], [/^(un)?bound/i, 'เปลี่ยนบัญชีที่เชื่อม'], [/^\[superadmin\] deleted user/i, 'ลบผู้ใช้'],
  [/^message \d+ edited/i, 'แก้ข้อความ'], [/^created group/i, 'สร้างกลุ่มแชท'], [/^deleted group/i, 'ลบกลุ่มแชท'], [/^(added \d+ members|removed user)/i, 'แก้สมาชิกกลุ่มแชท'],
  [/^schedule deleted/i, 'ลบนัดหมาย'], [/^toggled schedule/i, 'เปลี่ยนสถานะนัดหมาย'], [/^(archived|cleared) all past/i, 'เก็บนัดหมายที่ผ่านไปแล้ว'],
  [/^post updated/i, 'แก้โพสต์'], [/voted on poll/i, 'ตอบโพล'], [/^poll added/i, 'สร้างโพล'], [/^comment deleted/i, 'ลบความเห็น'],
  [/^created user/i, 'สร้างบัญชี'], [/^deleted user|purged account|removed .* from org/i, 'ลบบัญชีหรือนำออกจากองค์กร'], [/^updated user details/i, 'แก้ข้อมูลผู้ใช้'], [/^role updated/i, 'เปลี่ยนบทบาท'],
  [/^updated leave quota/i, 'แก้จำนวนวันลา'], [/^meeting notes/i, 'เพิ่มบันทึกประชุม'], [/^created wiki/i, 'เขียนบทความวิกิ'], [/^updated wiki/i, 'แก้บทความวิกิ'], [/^deleted wiki/i, 'ลบบทความวิกิ'],
  [/^quotation created/i, 'สร้างใบเสนอราคา'], [/^quotation #/i, 'เปลี่ยนสถานะใบเสนอราคา'], [/google sheet/i, 'แก้ Google Sheets'], [/drive file/i, 'จัดการไฟล์ใน Drive'],
  [/line (bot|group|account)/i, 'ตั้งค่า LINE'], [/ai persona/i, 'ตั้งค่าบุคลิก AI'], [/^started uploading/i, 'อัปโหลดไฟล์'], [/^reprocessed/i, 'ให้ AI อ่านไฟล์ใหม่'],
];
function auditActionName(code) {
  const text = String(code || '');
  return AUDIT_ACTIONS[text.toUpperCase()] || (AUDIT_PATTERNS.find(([r]) => r.test(text)) || [])[1] || text.replace(/_/g, ' ');
}
