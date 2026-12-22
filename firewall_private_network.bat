@echo off
chcp 65001 >nul
net session >nul 2>&1
if %errorlevel% neq 0 (
  echo شغّل هذا الملف بزر الفأرة الأيمن ثم Run as administrator.
  pause
  exit /b 1
)
netsh advfirewall firewall add rule name="Grill Smart LAN TCP 5000" dir=in action=allow protocol=TCP localport=5000 profile=private
if %errorlevel% equ 0 (echo تم السماح بالاتصال المحلي على المنفذ 5000 لشبكة Private فقط.) else (echo تعذر إنشاء قاعدة الجدار الناري.)
pause
