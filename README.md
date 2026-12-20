# akilli-musteri-iliskileri
BMT-315 Yazılım Mühendisliği ekip projesi. Abonelerin ayrılma riskini analiz eden ve müşteri kaybını önlemek için aksiyon önerileri sunan web tabanlı karar destek sistemi.

## Windows otomatik kurulum

Python 3.14, Node.js 22, PostgreSQL 16 ve Git gereklidir. PostgreSQL servisi çalışmalı ve yerel pgpass.conf ayarlanmalıdır. Proje kökünde PowerShell ile:

```powershell
powershell -ExecutionPolicy Bypass -File .\setup.ps1
powershell -ExecutionPolicy Bypass -File .\start.ps1
```

Kurulum mevcut verileri ve ayarlanmış hesap parolalarını korur; ilk kurulumda admin ve yetkili parolaları istenir. Yarım kalan parola adımı yeniden çalıştırılabilir. Laya ilk kullanımda model indirebilir. Durdurmak için `powershell -ExecutionPolicy Bypass -File .\stop.ps1`. Son analiz iki rol için ortak olarak açılır.
